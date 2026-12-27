"""Phase 3: moderate-risk operations run only with a fresh, matching, single-use confirmation."""
import time
import unittest
from unittest import mock

from lcc.core import service as service_module
from lcc.core.audit import NullAuditLog
from lcc.core.model import Effect, Result, RiskLevel, Status
from lcc.core.params import IntRange, ParamSchema
from lcc.core.registry import Category, Operation, Registry, RegistryError, Reversibility
from lcc.core.service import OperationRefused, OperationService


class Confirmation(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.state = "deployment-A"
        self.preview_status = Status.OK
        reg = Registry()

        def run(p, _c):
            self.calls.append(dict(p))
            return Result(Status.OK, "changed")

        reg.register(Operation(
            "m.change", "Change Thing", Category.SYSTEM, "Changes a thing.", RiskLevel.MODERATE,
            (Effect.CHANGES_SYSTEM,), run, params=ParamSchema((IntRange("n", "N", 1, 5),)),
            reversible=Reversibility.ROLLBACK, undo_hint="Roll back from System Versions.",
            preview=lambda p, c: Result(self.preview_status, f"Would change {p['n']}."),
            fingerprint=lambda p, c: self.state))
        self.audit = NullAuditLog()
        self.svc = OperationService(reg, None, self.audit, max_risk=RiskLevel.MODERATE)

    def tearDown(self):
        self.svc.shutdown()

    def test_preview_then_run(self):
        preview, token = self.svc.preview("m.change", {"n": 2})
        self.assertEqual(preview.summary, "Would change 2.")
        self.assertTrue(token)
        self.assertEqual(self.calls, [])  # a preview changes nothing
        result, receipt = self.svc.run("m.change", {"n": 2}, confirmation=token)
        self.assertEqual(self.calls, [{"n": 2}])
        receipt_section = dict(result.sections[-1].pairs)
        self.assertEqual(receipt_section["Undo"], "Roll back from System Versions.")
        self.assertEqual(receipt_section["Outcome"], "OK")
        self.assertTrue(receipt.extra["confirmed"])

    def test_token_is_single_use(self):
        _, token = self.svc.preview("m.change", {"n": 2})
        self.svc.run("m.change", {"n": 2}, confirmation=token)
        with self.assertRaises(OperationRefused):
            self.svc.run("m.change", {"n": 2}, confirmation=token)
        self.assertEqual(len(self.calls), 1)

    def test_token_is_tied_to_the_parameters(self):
        _, token = self.svc.preview("m.change", {"n": 2})
        with self.assertRaises(OperationRefused):
            self.svc.run("m.change", {"n": 3}, confirmation=token)
        self.assertEqual(self.calls, [])

    def test_changed_state_since_preview_is_refused(self):
        _, token = self.svc.preview("m.change", {"n": 2})
        self.state = "deployment-B"
        with self.assertRaisesRegex(OperationRefused, "changed since the preview"):
            self.svc.run("m.change", {"n": 2}, confirmation=token)
        self.assertEqual(self.calls, [])
        self.assertTrue(self.audit.receipts[-1].refused)

    def test_expired_token_is_refused(self):
        _, token = self.svc.preview("m.change", {"n": 2})
        with mock.patch.object(service_module.time, "monotonic", return_value=time.monotonic() + 601):
            with self.assertRaisesRegex(OperationRefused, "10 minutes"):
                self.svc.run("m.change", {"n": 2}, confirmation=token)
        self.assertEqual(self.calls, [])

    def test_setting_the_clock_back_does_not_keep_a_token_alive(self):  # audit 2026-12-27
        with mock.patch.object(service_module.time, "time", return_value=0.0):  # wall clock jumps back
            _, token = self.svc.preview("m.change", {"n": 2})
        with mock.patch.object(service_module.time, "monotonic", return_value=time.monotonic() + 601):
            with self.assertRaisesRegex(OperationRefused, "10 minutes"):
                self.svc.run("m.change", {"n": 2}, confirmation=token)

    def test_unknown_operation_refusal_is_audited(self):
        with self.assertRaises(OperationRefused):
            self.svc.run("no.such_thing", {})
        last = self.audit.receipts[-1]
        self.assertTrue(last.refused)
        self.assertEqual(last.operation_id, "no.such_thing")

    def test_failed_preview_gives_no_token(self):
        self.preview_status = Status.UNSUPPORTED
        _, token = self.svc.preview("m.change", {"n": 2})
        self.assertEqual(token, "")

    def test_bad_parameters_refused_at_preview(self):
        with self.assertRaises(OperationRefused):
            self.svc.preview("m.change", {"n": 99})

    def test_registry_requires_changing_operations_to_state_reversibility(self):
        with self.assertRaises(RegistryError):
            Registry().register(Operation("m.bad", "B", Category.SYSTEM, "s", RiskLevel.LOW,
                                          (Effect.CHANGES_APPS,), lambda p, c: None))


if __name__ == "__main__":
    unittest.main()
