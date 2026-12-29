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

    # Phase 5: a destructive operation needs a typed confirmation phrase; nothing else may have one.
    def test_destructive_requires_a_typed_phrase(self):
        full = dict(risk=RiskLevel.DESTRUCTIVE, reversible=Reversibility.NONE,
                    preview=lambda p, c: Result(Status.OK, "p"), fingerprint=lambda p, c: "f", undo_hint="u")
        for missing in ("fingerprint", "undo_hint", "confirm_phrase"):
            kw = dict(full, confirm_phrase=lambda p, c: "x")
            kw[missing] = None if missing != "undo_hint" else ""
            with self.subTest(missing=missing), self.assertRaises(RegistryError):
                Registry().register(_op(**kw))
        Registry().register(_op(**full, confirm_phrase=lambda p, c: "x"))
        with self.assertRaises(RegistryError):
            Registry().register(_op(risk=RiskLevel.HIGH, reversible=Reversibility.NONE,
                                    preview=lambda p, c: Result(Status.OK, "p"), fingerprint=lambda p, c: "f",
                                    undo_hint="u", confirm_phrase=lambda p, c: "x"))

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
        # 23 from Phase 1, 2 list-based (Phase 2), 6 maintenance (Phase 3), 5 service operations (Phase 4),
        # 1 PackageKit check (Phase 6), 1 "Update Linux Command Center".
        self.assertEqual(len(self.reg.all()), 38)
        for op_id in ("system.service_logs", "software.app_details",
                      "maintenance.install_app", "maintenance.remove_app", "advanced.service_stop"):
            self.assertIsNotNone(self.reg.get(op_id).choices)

    # Changed in Phase 3: this test was "every built-in operation is read-only".
    # Changed in Phase 4: Advanced holds the only high-risk operations. Everything outside
    # Maintenance and Advanced is still read-only, Maintenance is low or moderate, Advanced
    # is high, and nothing anywhere is destructive.
    def test_only_maintenance_and_advanced_change_anything(self):
        allowed = {Category.MAINTENANCE: (RiskLevel.LOW, RiskLevel.MODERATE), Category.ADVANCED: (RiskLevel.HIGH,)}
        for op in self.reg.all():
            with self.subTest(op=op.id):
                self.assertLess(op.risk, RiskLevel.DESTRUCTIVE)
                if op.category not in allowed:
                    self.assertIs(op.risk, RiskLevel.READ_ONLY)
                    self.assertIs(op.reversible, Reversibility.NOT_APPLICABLE)
                else:
                    self.assertIn(op.risk, allowed[op.category])
                    self.assertIsNot(op.reversible, Reversibility.NOT_APPLICABLE)
                    self.assertTrue(op.undo_hint)

    def test_moderate_operation_without_fingerprint_is_rejected(self):  # audit 2026-12-27
        with self.assertRaisesRegex(RegistryError, "need a fingerprint"):
            Registry().register(Operation("x.change", "X", Category.MAINTENANCE, "s", RiskLevel.MODERATE,
                                          (Effect.CHANGES_APPS,), lambda p, c: None, reversible=Reversibility.UNDO,
                                          preview=lambda p, c: None))

    def test_moderate_and_high_operations_have_preview_and_fingerprint(self):
        confirmed = [op for op in self.reg.all() if op.risk >= RiskLevel.MODERATE]
        self.assertEqual(len(confirmed), 11)
        for op in confirmed:
            with self.subTest(op=op.id):
                self.assertIsNotNone(op.preview)
                self.assertIsNotNone(op.fingerprint)

    def test_high_needs_fingerprint_and_undo_hint(self):
        base = dict(risk=RiskLevel.HIGH, reversible=Reversibility.UNDO, preview=lambda p, c: None)
        with self.assertRaises(RegistryError):
            Registry().register(_op(**base, undo_hint="u"))
        with self.assertRaises(RegistryError):
            Registry().register(_op(**base, fingerprint=lambda p, c: ""))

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


class RunConfirmed(unittest.TestCase):
    def test_only_confirmed_operations_with_a_fingerprint_may_run_what_was_confirmed(self):
        from lcc.core.model import Effect, Result, RiskLevel, Status
        from lcc.core.registry import Category, Operation, Registry, RegistryError, Reversibility
        ok = lambda *a: Result(Status.OK, "ok")  # noqa: E731
        with self.assertRaises(RegistryError):
            Registry().register(Operation("demo.low", "Demo", Category.SYSTEM, "s", RiskLevel.LOW,
                                          (Effect.DELETES_CACHE,), ok, reversible=Reversibility.NONE,
                                          run_confirmed=ok))
