"""Phase 7: the self-test runs read-only operations, only previews changing ones, and never
changes anything, whatever the session allows. Fake operations and a fake computer only."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lcc.backends.dbus import DBusUnavailable
from lcc.core.audit import NullAuditLog
from lcc.core.model import Effect, KeyValue, Result, RiskLevel, Status
from lcc.core.params import Choice, Identifier, ParamSchema
from lcc.core.registry import Category, Operation, Registry, Reversibility
from lcc.core.service import OperationRefused, OperationService
from lcc.platform.detect import Platform
from lcc.platform.profiles import Family
from lcc.selftest import runner
from lcc.selftest.report import FAILED, NOT_HERE, SKIPPED, UNKNOWN, WARN, WORKS, Report


class Bus:
    def __init__(self, broken=False):
        self.broken = broken

    def get_property(self, name, path, interface, prop):
        if self.broken:
            raise DBusUnavailable("cannot reach the system bus: no socket")
        return {"Version": "256", "BackendName": "js", "BackendVersion": "125"}[prop]


class Files:
    def read(self, path):
        return None


class Executor:
    def __init__(self, present=("lsblk", "lscpu", "ip", "journalctl", "rpm-ostree", "flatpak")):
        self.present = set(present)

    def available(self, name):
        return name in self.present


class Context:
    def __init__(self, family=Family.BAZZITE, bus=None, executor=None):
        self.platform = Platform(os_name="Test OS", family=family)
        self.system_bus = bus or Bus()
        self.files = Files()
        self.executor = executor or Executor()


class Fixture(unittest.TestCase):
    def setUp(self):
        self.ran, self.previewed, self.fingerprinted = [], [], []
        reg = self.reg = Registry()

        def changer(level):
            return lambda p, c: self.ran.append(level) or Result(Status.OK, "changed")

        reg.register(Operation("t.read", "Read thing", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                               (Effect.READS_SYSTEM_STATE,), lambda p, c: self.ran.append("read") or Result(Status.OK, "ok")))
        reg.register(Operation("t.pick", "Pick thing", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                               (Effect.READS_SYSTEM_STATE,), lambda p, c: Result(Status.OK, f"picked {p['x']}"),
                               params=ParamSchema((Choice("x", "X", ("a", "b")),)),
                               choices=lambda c: {"x": [("b", "B"), ("a", "A")]}))
        reg.register(Operation("t.warn", "Warn thing", Category.STORAGE, "s", RiskLevel.READ_ONLY,
                               (Effect.READS_SYSTEM_STATE,), lambda p, c: Result(Status.WARNING, "disk full")))
        reg.register(Operation("t.low", "Low change", Category.MAINTENANCE, "s", RiskLevel.LOW,
                               (Effect.DELETES_CACHE,), changer("low"), reversible=Reversibility.NONE))
        for level in (RiskLevel.MODERATE, RiskLevel.HIGH):
            reg.register(Operation(
                f"t.level{int(level)}", f"Change {int(level)}", Category.ADVANCED, "s", level,
                (Effect.CHANGES_SERVICES,), changer(int(level)), reversible=Reversibility.UNDO,
                preview=lambda p, c, lv=int(level): self.previewed.append(lv) or Result(Status.WARNING, "would change"),
                fingerprint=lambda p, c, lv=int(level): self.fingerprinted.append(lv) or "same", undo_hint="u"))
        self.services = []

    def tearDown(self):
        for s in self.services:
            s.shutdown()

    def service(self, ceiling=RiskLevel.READ_ONLY, context=None):
        s = OperationService(self.reg, context or Context(), NullAuditLog(), max_risk=ceiling)
        self.services.append(s)
        return s

    def run_all(self, ceiling=RiskLevel.READ_ONLY, context=None, probe=None):
        svc = self.service(ceiling, context)
        return runner.run_all(self.reg, svc, svc.context, probe)

    def by_name(self, report):
        return {c.name: c for c in report.checks}


class NeverChangesAnything(Fixture):
    def test_in_every_session_only_read_only_operations_run(self):
        for ceiling in (RiskLevel.READ_ONLY, RiskLevel.MODERATE, RiskLevel.HIGH):
            with self.subTest(ceiling=ceiling):
                self.ran.clear()
                report, _text = self.run_all(ceiling)
                self.assertEqual(self.ran, ["read"])
                self.assertEqual(sorted(set(self.previewed)), [2, 3])

    def test_previews_make_no_confirmation_token(self):
        svc = self.service(RiskLevel.HIGH)
        runner.run(runner.build_plan(self.reg, svc, svc.context), Report(started="x"))
        self.assertEqual(svc._pending, {})


class Outcomes(Fixture):
    def test_results_and_reasons(self):
        report, text = self.run_all(probe=lambda: (True, 2, ""))
        c = self.by_name(report)
        self.assertEqual(c["Read thing"].outcome, WORKS)
        self.assertEqual(c["Pick thing"].why, "picked b")  # the first value offered
        self.assertEqual(c["Warn thing"].outcome, WARN)
        self.assertEqual(c["Low change"].outcome, SKIPPED)
        self.assertEqual(c["Change 2"].outcome, WORKS)
        self.assertIn("read, and the same twice", c["Change 2"].why)
        self.assertEqual(c["System bus and systemd"].outcome, WORKS)
        self.assertEqual(c["Permission service (Polkit)"].outcome, WORKS)
        self.assertEqual(c["Permission rule for destructive operations"].outcome, NOT_HERE)
        self.assertEqual(c["Gamepad support"].outcome, WORKS)
        self.assertEqual(c["Nothing destructive is switched on"].outcome, WORKS)
        self.assertEqual(c["Changes need a confirmation"].outcome, WORKS)
        self.assertEqual(c["Program: rpm-ostree"].outcome, WORKS)
        self.assertEqual(c["Program: pkcon"].outcome, NOT_HERE)

    def test_a_broken_gate_is_found_without_changing_anything(self):  # audit 2026-12-27
        from lcc.core import service as service_mod
        real_ran = list(self.ran)
        # Break the gate: confirmation is no longer needed for anything.
        with mock.patch.object(service_mod, "CONFIRM_AT", RiskLevel.DESTRUCTIVE):
            report, _ = self.run_all(RiskLevel.HIGH)
        c = self.by_name(report)["Changes need a confirmation"]
        self.assertEqual(c.outcome, FAILED)
        self.assertIn("nothing was changed", c.why)
        self.assertEqual([r for r in self.ran if r not in real_ran and r != "read"], [])

    def test_order_is_app_connections_operations_previews_safety(self):
        report, _ = self.run_all()
        sections = []
        for c in report.checks:
            if not sections or sections[-1] != c.section:
                sections.append(c.section)
        self.assertEqual(sections[:2], ["The app", "Connections to the system"])
        self.assertTrue(sections[2].startswith("Read-only operations"))
        self.assertTrue(any(s.startswith("Previews of changes") for s in sections))
        self.assertEqual(sections[-1], "Safety rules")

    def test_no_bus_is_a_problem_with_a_plain_reason(self):
        report, text = self.run_all(context=Context(bus=Bus(broken=True)))
        bus = self.by_name(report)["System bus and systemd"]
        self.assertEqual(bus.outcome, FAILED)
        self.assertEqual(bus.why, "Cannot reach the system bus: no socket.")
        self.assertIn("Problems, and why", text)

    def test_missing_expected_program_is_a_problem(self):
        report, _ = self.run_all(context=Context(executor=Executor(present=("lsblk",))))
        c = self.by_name(report)
        self.assertEqual(c["Program: ip"].outcome, FAILED)
        self.assertEqual(c["Program: rpm-ostree"].outcome, FAILED)  # Bazzite should have it

    def test_package_system_expectations(self):
        report, _ = self.run_all(context=Context(Family.UBUNTU, executor=Executor(("lsblk", "lscpu", "ip", "journalctl"))))
        c = self.by_name(report)
        self.assertEqual(c["Program: rpm-ostree"].outcome, NOT_HERE)
        self.assertIn("packagekit-tools", c["Program: pkcon"].why)

    def test_a_check_that_crashes_is_reported_not_raised(self):
        self.reg.register(Operation("t.boom", "Boom", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                                    (Effect.READS_SYSTEM_STATE,), lambda p, c: 1 / 0))
        report, _ = self.run_all()
        self.assertEqual(self.by_name(report)["Boom"].outcome, FAILED)

    def test_no_choices_means_not_here(self):
        self.reg.register(Operation("t.empty", "Empty pick", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                                    (Effect.READS_SYSTEM_STATE,), lambda p, c: Result(Status.OK, "x"),
                                    params=ParamSchema((Identifier("x", "X", r"[a-z]+"),)), choices=lambda c: {"x": []}))
        report, _ = self.run_all()
        self.assertEqual(self.by_name(report)["Empty pick"].outcome, NOT_HERE)

    def test_problem_details_include_the_results_own_lines(self):
        self.reg.register(Operation("t.odd", "Odd", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                                    (Effect.READS_SYSTEM_STATE,),
                                    lambda p, c: Result(Status.UNKNOWN, "unclear",
                                                        (KeyValue("x", (("Apps", "Flatpak is missing"),)),))))
        report, _ = self.run_all()
        odd = self.by_name(report)["Odd"]
        self.assertEqual(odd.outcome, UNKNOWN)
        self.assertIn("Apps: Flatpak is missing", odd.detail)


class PreviewOutcome(unittest.TestCase):
    def test_table(self):
        o = runner.preview_outcome
        self.assertEqual(o(Status.OK, "x", "read, and the same twice"), WORKS)
        self.assertEqual(o(Status.WARNING, "would change", "read, and the same twice"), WORKS)
        self.assertEqual(o(Status.WARNING, "x", "read, but changed between two reads"), WARN)
        self.assertEqual(o(Status.OK, "x", "could not be read (TimeoutError)"), FAILED)
        self.assertEqual(o(Status.FAILED, "Nothing to go back to.", "not read"), WARN)
        self.assertEqual(o(Status.FAILED, "flatpak reported an error.", "not read"), FAILED)
        self.assertEqual(o(Status.UNSUPPORTED, "x", "not read"), NOT_HERE)
        self.assertEqual(o(Status.UNKNOWN, "x", "not read"), UNKNOWN)


class RunLoop(unittest.TestCase):
    def test_progress_timing_and_stop(self):
        ticks = iter(range(100))
        steps = [runner.Step("S", f"n{i}", lambda: (WORKS, "ok", "")) for i in range(5)]
        seen = []
        report = runner.run(steps, Report(started="x"), lambda i, n, name: seen.append((i, n, name)),
                            should_stop=lambda: len(seen) >= 3, clock=lambda: next(ticks))
        self.assertTrue(report.stopped_early)
        self.assertEqual(len(report.checks), 3)
        self.assertEqual(report.checks[0].seconds, 1)
        self.assertEqual(seen[0], (0, 5, "n0"))


class ServiceCheckPreview(Fixture):
    def test_check_preview_rules(self):
        svc = self.service()  # read-only session: previews can still be checked
        result, target = svc.check_preview("t.level3")
        self.assertEqual(result.summary, "would change")
        self.assertEqual(target, "read, and the same twice")
        self.assertEqual(self.fingerprinted, [3, 3])
        for op_id in ("t.read", "t.low", "nope.nope"):
            with self.subTest(op=op_id), self.assertRaises(OperationRefused):
                svc.check_preview(op_id)
        self.assertEqual(self.ran, [])

    def test_check_preview_never_for_destructive(self):
        self.reg.register(Operation("t.wipe", "Wipe", Category.ADVANCED, "s", RiskLevel.DESTRUCTIVE,
                                    (Effect.ERASES_DATA,), lambda p, c: Result(Status.OK, "x"),
                                    reversible=Reversibility.NONE, preview=lambda p, c: Result(Status.OK, "p"),
                                    fingerprint=lambda p, c: "f", undo_hint="u", confirm_phrase=lambda p, c: "w"))
        with self.assertRaises(OperationRefused):
            self.service(RiskLevel.HIGH).check_preview("t.wipe")

    def test_lists_stay_within_the_session_and_checks_are_logged(self):
        svc = self.service()
        with self.assertRaises(OperationRefused):
            svc.options("t.level3")  # the ordinary list lookup keeps to the session's limit
        self.assertNotIn("for_check", svc.options.__code__.co_varnames)
        svc.check_preview("t.level2")
        receipt = svc.audit.receipts[-1]
        self.assertEqual(receipt.operation_id, "t.level2")
        self.assertTrue(receipt.extra["self_test"])
        self.assertIn("nothing changed", receipt.summary)
        self.assertFalse(receipt.refused)

    def test_fixed_lists_supply_their_own_first_value(self):
        seen = []
        self.reg.register(Operation(
            "t.scoped", "Scoped change", Category.MAINTENANCE, "s", RiskLevel.MODERATE, (Effect.CHANGES_SERVICES,),
            lambda p, c: Result(Status.OK, "x"), reversible=Reversibility.NONE,
            preview=lambda p, c: seen.append(dict(p)) or Result(Status.OK, "would"),
            params=ParamSchema((Choice("app", "App", ("one", "two")), Choice("scope", "Scope", ("all", "me")))),
            choices=lambda c: {"app": [("two", "Two")]}, fingerprint=lambda p, c: "same"))
        result, _target = self.service().check_preview("t.scoped")
        self.assertEqual(seen, [{"app": "two", "scope": "all"}])
        self.assertEqual(result.summary, "would")


class Gates(unittest.TestCase):
    def test_which_rule_refused(self):
        self.assertEqual(runner.refusal_gate("“X” needs to be previewed and confirmed first."), "confirmation")
        self.assertEqual(runner.refusal_gate("“X” is a high operation, which this version of the app does not allow."),
                         "session")
        self.assertEqual(runner.refusal_gate("Unit: not allowed"), "other")

    def test_summary_says_when_the_confirmation_rule_was_not_reached(self):
        text = runner.safety_summary(3, {"confirmation": ["A"], "session": ["B", "C"], "other": []})
        self.assertIn("1 because they had no preview and confirmation", text)
        self.assertIn("2 because this session does not allow them", text)


class Privacy(unittest.TestCase):
    def test_computer_named_after_the_system_is_kept(self):
        plat = Platform(os_id="fedora", os_name="Fedora Linux 41", family=Family.FEDORA)
        with mock.patch("os.uname") as uname, mock.patch("getpass.getuser", return_value="al"), \
                mock.patch("os.path.expanduser", return_value="/home/al"):
            uname.return_value.nodename = "fedora"
            values = runner.personal_values(plat)
            self.assertNotIn("fedora", values)
            uname.return_value.nodename = "deskpc.example.org"
            values = runner.personal_values(plat)
        self.assertEqual(values["deskpc"], "[computer name]")
        self.assertEqual(values["example.org"], "[network domain]")
        self.assertEqual(values["al"], "[user]")

    def test_real_name_and_search_domains_are_hidden(self):  # audit 2026-12-27
        import pwd
        entry = mock.Mock(pw_gecos="Ada Lovelace,,,")
        resolv = "nameserver 192.168.1.1\nsearch corp.example.com lan\n"
        with mock.patch.object(pwd, "getpwuid", return_value=entry), \
                mock.patch("pathlib.Path.read_text", return_value=resolv):
            values = runner.personal_values()
        self.assertEqual(values["Ada Lovelace"], "[name]")
        self.assertEqual(values["Lovelace"], "[name]")
        self.assertEqual(values["corp.example.com"], "[network domain]")
        self.assertNotIn("lan", values)

    def test_program_output_is_left_out_unless_it_is_an_error(self):
        unclear = Result(Status.UNKNOWN, "The output could not be understood.", technical="lsblk -J",
                         raw_output='{"serial": "S3X"}')
        detail = runner._detail(unclear)
        self.assertNotIn("S3X", detail)
        self.assertIn("left out", detail)
        failed = Result(Status.FAILED, "flatpak reported an error.", technical="flatpak x", raw_output="error: no remote")
        self.assertIn("error: no remote", runner._detail(failed))


class SavingAndCommandLine(unittest.TestCase):
    def test_save(self):
        with tempfile.TemporaryDirectory() as d:
            path = runner.save("# report", base=Path(d))
            self.assertEqual(path.read_text(), "# report")
            self.assertEqual(path.parent.name, "self-tests")

    def test_cli_prints_and_saves_and_sets_exit_code(self):
        from lcc.selftest import cli
        reg = Registry()
        reg.register(Operation("t.read", "Read thing", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                               (Effect.READS_SYSTEM_STATE,), lambda p, c: Result(Status.OK, "ok")))
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict("os.environ", {"XDG_STATE_HOME": d}), \
                mock.patch.object(cli, "build_registry", return_value=reg), \
                mock.patch.object(cli.Context, "default", return_value=Context()), \
                mock.patch.object(cli, "AuditLog", NullAuditLog), \
                mock.patch.object(cli, "gamepad_probe", return_value=(False, 0, "no SDL3")), \
                mock.patch("sys.stderr", io.StringIO()):
            out = io.StringIO()
            code = cli.main(out)
            self.assertIn("# Linux Command Center: self-test report", out.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual(len(list((Path(d) / "linux-command-center" / "self-tests").iterdir())), 1)

    def test_a_crash_has_its_own_exit_code(self):
        from lcc.selftest import cli
        with mock.patch.object(cli, "_main", side_effect=RuntimeError("boom")), \
                mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(cli.main(io.StringIO()), cli.CRASHED)
        self.assertIn("The self-test crashed: RuntimeError: boom", err.getvalue())
        self.assertNotIn(cli.CRASHED, (0, 1))

    def test_self_test_switch_is_parsed(self):
        from lcc.ui.app import parse_args, session_ceiling
        args, _ = parse_args(["--self-test"])
        self.assertTrue(args.self_test)
        self.assertIs(session_ceiling(args), RiskLevel.READ_ONLY)


if __name__ == "__main__":
    unittest.main()
