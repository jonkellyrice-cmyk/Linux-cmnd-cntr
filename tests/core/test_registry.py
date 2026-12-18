import unittest

from lcc.core.model import Effect, Result, RiskLevel, Status
from lcc.core.registry import Category, Operation, Registry, RegistryError, Reversibility
from lcc.operations import build_registry


def _op(**kw):
    base = dict(id="test.op", title="T", category=Category.SYSTEM, summary="S", risk=RiskLevel.READ_ONLY,
                effects=(Effect.READS_SYSTEM_STATE,), run=lambda p, c: Result(Status.OK, "ok"))
    base.update(kw)
    return Operation(**base)


class RegistryRules(unittest.TestCase):
    def test_rejects_duplicate_ids(self):
        reg = Registry()
        reg.register(_op())
        with self.assertRaises(RegistryError):
            reg.register(_op())

    def test_rejects_bad_ids(self):
        for bad in ("", "noDot", "Upper.case", "a.b c", "a..b", "../x"):
            with self.subTest(bad=bad), self.assertRaises(RegistryError):
                Registry().register(_op(id=bad))

    def test_moderate_and_above_require_preview(self):
        for level in (RiskLevel.MODERATE, RiskLevel.HIGH, RiskLevel.DESTRUCTIVE):
            with self.subTest(level=level), self.assertRaises(RegistryError):
                Registry().register(_op(risk=level, reversible=Reversibility.NONE))

    def test_read_only_cannot_claim_reversibility(self):
        with self.assertRaises(RegistryError):
            Registry().register(_op(reversible=Reversibility.UNDO))

    def test_unknown_lookup(self):
        with self.assertRaises(RegistryError):
            Registry().get("nope.nope")


class BuiltInCatalogue(unittest.TestCase):
    def setUp(self):
        self.reg = build_registry()

    def test_catalogue_is_complete(self):
        # 23 from Phase 1, 2 list-based operations from Phase 2, 6 maintenance operations from Phase 3.
        self.assertEqual(len(self.reg.all()), 31)
        for op_id in ("system.service_logs", "software.app_details",
                      "maintenance.install_app", "maintenance.remove_app"):
            self.assertIsNotNone(self.reg.get(op_id).choices)

    # Changed in Phase 3: this test was "every built-in operation is read-only". Phase 3 adds
    # low and moderate maintenance operations, so it now says: everything outside Maintenance
    # is still read-only, and nothing anywhere is above moderate.
    def test_only_maintenance_changes_anything(self):
        for op in self.reg.all():
            with self.subTest(op=op.id):
                self.assertLessEqual(op.risk, RiskLevel.MODERATE)
                if op.category is not Category.MAINTENANCE:
                    self.assertIs(op.risk, RiskLevel.READ_ONLY)
                    self.assertIs(op.reversible, Reversibility.NOT_APPLICABLE)
                else:
                    self.assertGreaterEqual(op.risk, RiskLevel.LOW)
                    self.assertIsNot(op.reversible, Reversibility.NOT_APPLICABLE)
                    self.assertTrue(op.undo_hint)

    def test_moderate_operations_have_preview_and_fingerprint(self):
        moderate = [op for op in self.reg.all() if op.risk is RiskLevel.MODERATE]
        self.assertEqual(len(moderate), 5)
        for op in moderate:
            with self.subTest(op=op.id):
                self.assertIsNotNone(op.preview)
                self.assertIsNotNone(op.fingerprint)

    def test_every_operation_explains_itself(self):
        for op in self.reg.all():
            with self.subTest(op=op.id):
                self.assertGreater(len(op.summary), 30)
                self.assertTrue(op.effects)
                self.assertTrue(op.technical)

    def test_internet_contact_is_declared(self):
        op = self.reg.get("software.updates_available")
        self.assertIn(Effect.CONTACTS_INTERNET, op.effects)

    def test_search(self):
        ids = {op.id for op in self.reg.search("nvidia")}
        self.assertIn("gpu.nvidia_status", ids)
        self.assertEqual(self.reg.search("zzzz-nothing"), [])


if __name__ == "__main__":
    unittest.main()
