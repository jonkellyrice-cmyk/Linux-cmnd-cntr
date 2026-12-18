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

    def test_phase1_ceiling_is_read_only(self):
        self.assertIs(MAX_ENABLED_RISK, RiskLevel.READ_ONLY)

    def test_ceiling_cannot_be_raised(self):
        with self.assertRaises(ValueError):
            OperationService(self.reg, None, self.audit, max_risk=RiskLevel.HIGH)

    def test_every_level_above_read_only_is_refused_and_never_runs(self):
        for level in (1, 2, 3, 4):
            with self.subTest(level=level), self.assertRaises(OperationRefused):
                self.svc.run(f"t.level{level}")
        self.assertEqual(self.calls, [])
        self.assertTrue(all(r.refused for r in self.audit.receipts))
        self.assertEqual(len(self.audit.receipts), 4)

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
