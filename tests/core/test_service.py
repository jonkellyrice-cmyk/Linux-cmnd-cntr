import time
import unittest

from lcc.core.audit import NullAuditLog
from lcc.core.model import Effect, Result, RiskLevel, Status
from lcc.core.params import IntRange, ParamSchema
from lcc.core.registry import Category, Operation, Registry, Reversibility
from lcc.core.service import MAX_ENABLED_RISK, OperationRefused, OperationService


def _ok(_p, _c):
    return Result(Status.OK, "fine")


class Service(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.reg = Registry()

        def spy(params, ctx):
            self.calls.append(params)
            return Result(Status.OK, "ran")

        self.reg.register(Operation("t.read", "Read", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                                    (Effect.READS_SYSTEM_STATE,), spy,
                                    params=ParamSchema((IntRange("n", "N", 1, 5),))))
        for level in (RiskLevel.LOW, RiskLevel.MODERATE, RiskLevel.HIGH, RiskLevel.DESTRUCTIVE):
            self.reg.register(Operation(f"t.level{int(level)}", "W", Category.SYSTEM, "s", level,
                                        (Effect.READS_SYSTEM_STATE,), spy, reversible=Reversibility.NONE,
                                        preview=lambda p, c: Result(Status.OK, "p")))
        self.reg.register(Operation("t.boom", "Boom", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                                    (Effect.READS_SYSTEM_STATE,), lambda p, c: 1 / 0))
        self.reg.register(Operation("t.slow", "Slow", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                                    (Effect.READS_SYSTEM_STATE,), lambda p, c: time.sleep(5), timeout_s=1))
        self.audit = NullAuditLog()
        self.svc = OperationService(self.reg, context=None, audit=self.audit)

    def tearDown(self):
        self.svc.shutdown()

    # Changed in Phase 3: the build ceiling went from READ_ONLY to MODERATE (owner-approved roadmap).
    # High and destructive are still refused, and a session can still be held to read-only.

    def test_build_ceiling_is_moderate(self):
        self.assertIs(MAX_ENABLED_RISK, RiskLevel.MODERATE)

    def test_ceiling_cannot_be_raised(self):
        for level in (RiskLevel.HIGH, RiskLevel.DESTRUCTIVE):
            with self.subTest(level=level), self.assertRaises(ValueError):
                OperationService(self.reg, None, self.audit, max_risk=level)

    def test_high_and_destructive_are_refused_and_never_run(self):
        for level in (3, 4):
            with self.subTest(level=level), self.assertRaises(OperationRefused):
                self.svc.run(f"t.level{level}")
        self.assertEqual(self.calls, [])
        self.assertTrue(all(r.refused for r in self.audit.receipts))
        self.assertEqual(len(self.audit.receipts), 2)

    def test_read_only_session_refuses_every_level_above_read_only(self):
        svc = OperationService(self.reg, None, self.audit, max_risk=RiskLevel.READ_ONLY)
        try:
            for level in (1, 2, 3, 4):
                with self.subTest(level=level), self.assertRaises(OperationRefused):
                    svc.run(f"t.level{level}")
            with self.assertRaises(OperationRefused):
                svc.preview("t.level2")
        finally:
            svc.shutdown()
        self.assertEqual(self.calls, [])

    def test_low_runs_with_a_receipt_and_no_confirmation(self):
        result, receipt = self.svc.run("t.level1")
        self.assertIs(result.status, Status.OK)
        self.assertEqual(result.sections[-1].title, "Receipt")
        self.assertEqual(len(self.calls), 1)

    def test_moderate_never_runs_without_confirmation(self):
        for token in (None, "", "made-up"):
            with self.subTest(token=token), self.assertRaises(OperationRefused):
                self.svc.run("t.level2", confirmation=token)
        self.assertEqual(self.calls, [])

    def test_unknown_operation_refused(self):
        with self.assertRaises(OperationRefused):
            self.svc.run("rm.rf")

    def test_bad_params_refused_before_running(self):
        for params in ({"n": 99}, {"n": "1; reboot"}, {"n": 1, "x": 2}, {}):
            with self.subTest(params=params), self.assertRaises(OperationRefused):
                self.svc.run("t.read", params)
        self.assertEqual(self.calls, [])

    def test_runs_with_validated_params_and_audits(self):
        result, receipt = self.svc.run("t.read", {"n": 3})
        self.assertIs(result.status, Status.OK)
        self.assertEqual(self.calls, [{"n": 3}])
        self.assertFalse(receipt.refused)
        self.assertEqual(self.audit.receipts[-1].operation_id, "t.read")

    def test_exception_becomes_failed_result(self):
        result, _ = self.svc.run("t.boom")
        self.assertIs(result.status, Status.FAILED)
        self.assertIn("ZeroDivisionError", result.technical)

    def test_timeout_becomes_failed_result(self):
        start = time.time()
        result, _ = self.svc.run("t.slow")
        self.assertIs(result.status, Status.FAILED)
        self.assertLess(time.time() - start, 4.5)


if __name__ == "__main__":
    unittest.main()
