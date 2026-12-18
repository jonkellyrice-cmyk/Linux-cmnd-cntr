"""OperationService.options(): the lists offered for an operation's list parameters."""
import threading
import unittest

from lcc.core.audit import NullAuditLog
from lcc.core.model import Effect, Result, RiskLevel, Status
from lcc.core.params import SYSTEMD_UNIT, Identifier, ParamSchema
from lcc.core.registry import Category, Operation, Registry, RegistryError, Reversibility
from lcc.core.service import OperationRefused, OperationService

UNIT = ParamSchema((Identifier("unit", "Service", SYSTEMD_UNIT),))


def _ok(_p, _c):
    return Result(Status.OK, "ran")


class Options(unittest.TestCase):
    def setUp(self):
        self.reg = Registry()
        self.audit = NullAuditLog()

        def listing(_ctx):
            return {"unit": [("a.service", "A"), ("b.service", "B")], "smuggled": [("x", "y")]}

        def broken(_ctx):
            raise RuntimeError("bus unavailable")

        self.release = threading.Event()

        def slow(_ctx):
            self.release.wait(30)  # outlasts the service's limit (timeout_s + 2 = 3 s) until the test ends
            return {"unit": []}

        for op_id, provider in (("t.list", listing), ("t.broken", broken), ("t.slow", slow)):
            self.reg.register(Operation(op_id, "L", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                                        (Effect.READS_SYSTEM_STATE,), _ok, params=UNIT, choices=provider,
                                        timeout_s=1))
        self.reg.register(Operation("t.plain", "P", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                                    (Effect.READS_SYSTEM_STATE,), _ok))
        self.reg.register(Operation("t.write", "W", Category.SYSTEM, "s", RiskLevel.HIGH,
                                    (Effect.READS_SYSTEM_STATE,), _ok, params=UNIT, reversible=Reversibility.UNDO,
                                    choices=listing, preview=_ok, fingerprint=lambda p, c: "f", undo_hint="u"))
        self.svc = OperationService(self.reg, None, self.audit, max_risk=RiskLevel.MODERATE)

    def tearDown(self):
        self.release.set()
        self.svc.shutdown()

    def test_lists_only_declared_parameters(self):
        choices, message = self.svc.options("t.list")
        self.assertEqual(choices, {"unit": [("a.service", "A"), ("b.service", "B")]})
        self.assertEqual(message, "")
        self.assertEqual(self.audit.receipts, [])  # reading a list runs no operation

    def test_failure_and_timeout_become_messages(self):
        self.assertEqual(self.svc.options("t.broken"), ({}, "bus unavailable"))
        choices, message = self.svc.options("t.slow")
        self.assertEqual(choices, {})
        self.assertIn("in time", message)

    def test_no_provider_gives_nothing(self):
        self.assertEqual(self.svc.options("t.plain"), ({}, ""))

    def test_unknown_and_over_ceiling_refused(self):
        for op_id in ("nope.nope", "t.write"):
            with self.subTest(op=op_id), self.assertRaises(OperationRefused):
                self.svc.options(op_id)

    def test_listed_value_is_still_validated_when_run(self):
        with self.assertRaises(OperationRefused):
            self.svc.run("t.list", {"unit": "--help"})
        result, _ = self.svc.run("t.list", {"unit": "a.service"})
        self.assertIs(result.status, Status.OK)

    def test_registry_requires_parameters_for_a_choices_list(self):
        with self.assertRaises(RegistryError):
            Registry().register(Operation("t.bad", "B", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                                          (Effect.READS_SYSTEM_STATE,), _ok, choices=lambda c: {}))


if __name__ == "__main__":
    unittest.main()
