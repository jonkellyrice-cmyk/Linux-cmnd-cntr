"""Phase 5: the destructive-operation framework. Only fake operations; none is in the catalogue."""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from lcc.core import service as service_mod
from lcc.core.audit import NullAuditLog
from lcc.core.model import Effect, Result, RiskLevel, Status
from lcc.core.registry import Category, Operation, Registry, Reversibility
from lcc.core.service import OperationRefused, OperationService


class Gate:
    def __init__(self, answer=(True, "authorized"), exc=None):
        self.answer, self.exc, self.asked = answer, exc, []

    def authorize(self, title):
        self.asked.append(title)
        if self.exc:
            raise self.exc
        return self.answer


class Audit(NullAuditLog):
    def __init__(self):
        self.receipts = []

    def record(self, receipt):
        self.receipts.append(receipt)


def approved(*ids):
    return mock.patch.object(service_mod, "DESTRUCTIVE_APPROVED", frozenset(ids))


class Destructive(unittest.TestCase):
    def setUp(self):
        self.ran = []
        self.target = {"id": "loop7-1GiB"}
        self.reg = Registry()
        self.reg.register(Operation(
            "test.wipe", "Wipe test device", Category.ADVANCED, "s", RiskLevel.DESTRUCTIVE,
            (Effect.ERASES_DATA,), lambda p, c: self.ran.append(1) or Result(Status.OK, "wiped"),
            reversible=Reversibility.NONE, preview=lambda p, c: Result(Status.OK, "Will erase loop7"),
            fingerprint=lambda p, c: self.target["id"], undo_hint="None: restore from a backup.",
            confirm_phrase=lambda p, c: "erase loop7"))
        self.gate = Gate()
        self.audit = Audit()
        self.services = []

    def tearDown(self):
        for svc in self.services:
            svc.shutdown()

    def svc(self, gate="default"):
        ctx = SimpleNamespace(fresh_auth=self.gate if gate == "default" else gate)
        s = OperationService(self.reg, ctx, self.audit, max_risk=RiskLevel.DESTRUCTIVE)
        self.services.append(s)
        return s

    def refused(self, svc, token, typed="erase loop7"):
        with self.assertRaises(OperationRefused) as cm:
            svc.run("test.wipe", confirmation=token, typed=typed)
        self.assertEqual(self.ran, [])
        self.assertTrue(self.audit.receipts[-1].refused)
        return str(cm.exception)

    # --- the two locks ------------------------------------------------------------
    def test_ships_with_nothing_approved(self):
        self.assertEqual(service_mod.DESTRUCTIVE_APPROVED, frozenset())
        self.assertIs(service_mod.MAX_ENABLED_RISK, RiskLevel.HIGH)

    def test_no_destructive_session_while_nothing_is_approved(self):
        with self.assertRaises(ValueError):
            OperationService(self.reg, None, NullAuditLog(), max_risk=RiskLevel.DESTRUCTIVE)

    def test_unapproved_operation_refused_even_in_a_destructive_session(self):
        with approved("test.other"):
            svc = self.svc()
            with self.assertRaises(OperationRefused):
                svc.preview("test.wipe")
            self.refused(svc, None)
        self.assertEqual(self.gate.asked, [])

    def test_approved_operation_refused_in_a_high_session(self):
        with approved("test.wipe"):
            svc = OperationService(self.reg, SimpleNamespace(fresh_auth=self.gate), self.audit, max_risk=RiskLevel.HIGH)
            self.services.append(svc)
            with self.assertRaises(OperationRefused):
                svc.preview("test.wipe")
            self.refused(svc, None)

    # --- the happy path ------------------------------------------------------------
    def test_runs_only_with_preview_typed_phrase_and_fresh_password(self):
        with approved("test.wipe"):
            svc = self.svc()
            result, token = svc.preview("test.wipe")
            self.assertEqual(svc.phrase_for(token), "erase loop7")
            result, receipt = svc.run("test.wipe", confirmation=token, typed="erase loop7")
        self.assertEqual(self.ran, [1])
        self.assertEqual(self.gate.asked, ["Wipe test device"])
        self.assertEqual(receipt.extra, {"confirmed": True, "typed_confirmation": True, "fresh_authentication": True})
        self.assertIsNone(svc.phrase_for(token))  # spent

    # --- typed confirmation ----------------------------------------------------------
    def test_wrong_or_missing_text_refused_and_token_spent(self):
        with approved("test.wipe"):
            svc = self.svc()
            for typed in (None, "", "erase loop", "Erase loop7", "erase loop7 ", " erase loop7"):
                _, token = svc.preview("test.wipe")
                with self.subTest(typed=typed):
                    self.refused(svc, token, typed)
                    self.refused(svc, token, "erase loop7")  # the token is gone
        self.assertEqual(self.gate.asked, [])

    def test_no_preview_no_run(self):
        with approved("test.wipe"):
            self.refused(self.svc(), None)
            self.refused(self.svc(), "made-up-token")

    def test_bad_phrase_from_the_operation_gives_no_token(self):
        for bad in ("", "   ", "a\nb", "a\rb", "a\tb", "x" * 201, None, "erase\u200bloop7",
                    "erase \u202eloop7", "éfface", 7):
            reg = Registry()
            reg.register(Operation(
                "test.bad", "Bad", Category.ADVANCED, "s", RiskLevel.DESTRUCTIVE, (Effect.ERASES_DATA,),
                lambda p, c: Result(Status.OK, "x"), reversible=Reversibility.NONE,
                preview=lambda p, c: Result(Status.OK, "p"), fingerprint=lambda p, c: "f", undo_hint="u",
                confirm_phrase=lambda p, c, b=bad: b))
            with approved("test.bad"), self.subTest(bad=bad):
                svc = OperationService(reg, SimpleNamespace(fresh_auth=self.gate), self.audit,
                                       max_risk=RiskLevel.DESTRUCTIVE)
                self.services.append(svc)
                result, token = svc.preview("test.bad")
                self.assertEqual(result.status, Status.FAILED)
                self.assertEqual(token, "")

    # --- time limit ------------------------------------------------------------------
    def test_preview_expires_after_two_minutes(self):
        self.assertEqual(service_mod.DESTRUCTIVE_TTL_S, 120)
        with approved("test.wipe"):
            svc = self.svc()
            _, token = svc.preview("test.wipe")
            with mock.patch.object(service_mod.time, "monotonic", return_value=time.monotonic() + 121):
                self.assertIn("2 minutes", self.refused(svc, token))

    # --- target revalidation -----------------------------------------------------------
    def test_changed_target_refused_before_the_password(self):
        with approved("test.wipe"):
            svc = self.svc()
            _, token = svc.preview("test.wipe")
            self.target["id"] = "loop7-2GiB"
            self.refused(svc, token)
        self.assertEqual(self.gate.asked, [])

    def test_target_changed_during_password_prompt_refused(self):
        target = self.target

        class SwapGate(Gate):
            def authorize(self, title):
                target["id"] = "sdb-500GB"
                return True, "authorized"

        with approved("test.wipe"):
            svc = self.svc(SwapGate())
            _, token = svc.preview("test.wipe")
            self.assertIn("waiting for the password", self.refused(svc, token))

    def test_preview_that_expired_during_the_password_prompt_refused(self):
        created = time.monotonic()

        class SlowGate(Gate):
            def authorize(self, title):
                clock.return_value = created + 121  # the person took over two minutes
                return True, "authorized"

        with approved("test.wipe"), mock.patch.object(service_mod.time, "monotonic", return_value=created) as clock:
            svc = self.svc(SlowGate())
            _, token = svc.preview("test.wipe")
            self.assertIn("2 minutes", self.refused(svc, token))

    # --- fresh password ------------------------------------------------------------------
    def test_only_a_real_true_from_the_gate_counts(self):
        for answer in (("yes", "x"), (1, "x"), ([True], "x"), (None, "x")):
            with approved("test.wipe"), self.subTest(answer=answer):
                svc = self.svc(Gate(answer))
                _, token = svc.preview("test.wipe")
                self.refused(svc, token)

    def test_password_refused_cancelled_missing_or_broken_means_no_run(self):
        for gate in (Gate((False, "not authorized")), Gate((False, "cancelled")), None,
                     Gate(exc=RuntimeError("bus gone")), SimpleNamespace()):
            with approved("test.wipe"), self.subTest(gate=gate):
                svc = self.svc(gate)
                _, token = svc.preview("test.wipe")
                self.refused(svc, token)

    def test_context_without_a_gate_refuses(self):
        with approved("test.wipe"):
            svc = OperationService(self.reg, None, self.audit, max_risk=RiskLevel.DESTRUCTIVE)
            self.services.append(svc)
            _, token = svc.preview("test.wipe")
            self.refused(svc, token)


if __name__ == "__main__":
    unittest.main()
