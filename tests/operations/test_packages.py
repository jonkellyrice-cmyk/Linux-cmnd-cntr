"""Phase 6: PackageKit operations, with a scripted fake executor: nothing real is ever run."""
import unittest
from pathlib import Path

from lcc.backends.exec import ExecResult, ProgramUnavailable
from lcc.core.audit import NullAuditLog
from lcc.core.model import RiskLevel, Status, Table
from lcc.core.registry import Registry
from lcc.core.service import OperationRefused, OperationService
from lcc.operations import packages as pk
from lcc.operations import software
from lcc.platform.detect import Platform
from lcc.platform.profiles import Family

UPDATES = (Path(__file__).resolve().parents[1] / "fixtures" / "pkcon_get_updates.txt").read_text()


class Exec:
    def __init__(self, answers, missing=()):
        self.answers, self.missing, self.calls = dict(answers), set(missing), []

    def run(self, name, args, timeout=15):
        args = tuple(args)
        self.calls.append((name, args))
        if name in self.missing:
            raise ProgramUnavailable(f"{name} is not installed")
        out = self.answers.get((name, args[-1]), ("", 0))
        text, code = out if isinstance(out, tuple) else (out, 0)
        return ExecResult((f"/usr/bin/{name}", *args), code, text, "")

    def available(self, name):
        return name not in self.missing

    def changing(self):
        return [c for c in self.calls if c[0] == "pkcon" and c[1][-1] == "update"]


class Ctx:
    def __init__(self, executor, family=Family.FEDORA):
        self.executor, self.platform = executor, Platform(family=family)


def service(ex, family=Family.FEDORA):
    reg = Registry()
    pk.register(reg)
    return OperationService(reg, Ctx(ex, family), NullAuditLog(), max_risk=RiskLevel.MODERATE)


class Parsing(unittest.TestCase):
    def test_fixture(self):
        rows = pk.parse_updates(UPDATES)
        self.assertEqual(rows[0], ("Security fix", "openssl-1:3.1.4-4.fc41.x86_64", "updates"))
        self.assertEqual([k for k, _p, _s in rows], ["Security fix", "Bug fix", "Improvement", "Normal"])

    def test_nothing_after_results_or_no_results_line(self):
        self.assertEqual(pk.parse_updates("Transaction:\tGetting updates\nResults:\n"), [])
        self.assertEqual(pk.parse_updates("Status:\tFinished\n"), [])

    def test_unknown_lines_are_not_guessed(self):
        for bad in ("Results:\nwhat is this\n", "Results:\nSecurity\n", "Results:\nMystery pkg-1 (x)\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pk.parse_updates(bad)

    def test_fingerprint_ignores_order_and_kind(self):
        rows = pk.parse_updates(UPDATES)
        swapped = [("Normal", p, s) for _k, p, s in reversed(rows)]
        self.assertEqual(pk.updates_fingerprint(rows), pk.updates_fingerprint(swapped))
        self.assertNotEqual(pk.updates_fingerprint(rows), pk.updates_fingerprint(rows[1:]))


class Arguments(unittest.TestCase):
    def test_check_never_asks_and_update_lets_polkit_ask(self):
        self.assertIn("--noninteractive", pk.GET_UPDATES_ARGS)
        self.assertEqual(pk.GET_UPDATES_ARGS[-1], "get-updates")
        self.assertEqual(pk.UPDATE_ARGS, ("--plain", "-y", "update"))
        self.assertFalse({"-n", "--noninteractive", "--only-download", "--allow-downgrade",
                          "--allow-reinstall", "--allow-untrusted"} & set(pk.UPDATE_ARGS))


class Platforms(unittest.TestCase):
    def test_refused_off_package_systems_before_running_anything(self):
        for family in (Family.BAZZITE, Family.FEDORA_ATOMIC, Family.OTHER):
            ex = Exec({("pkcon", "get-updates"): UPDATES})
            ctx = Ctx(ex, family)
            with self.subTest(family=family):
                for fn in (pk.run_check, pk.preview_update, pk.run_update):
                    self.assertIs(fn({}, ctx).status, Status.UNSUPPORTED)
                with self.assertRaises(RuntimeError):
                    pk.fingerprint_update({}, ctx)
                self.assertEqual(ex.calls, [])

    def test_image_systems_are_pointed_to_update_the_system(self):
        self.assertIn("Update the System", pk.run_check({}, Ctx(Exec({}), Family.BAZZITE)).summary)

    def test_missing_pkcon_is_unsupported(self):
        r = pk.run_check({}, Ctx(Exec({}, missing={"pkcon"}), Family.DEBIAN))
        self.assertIs(r.status, Status.UNSUPPORTED)


class Check(unittest.TestCase):
    def test_lists_updates_and_counts_security_fixes(self):
        r = pk.run_check({}, Ctx(Exec({("pkcon", "get-updates"): UPDATES})))
        self.assertIs(r.status, Status.WARNING)
        self.assertIn("4 system package update(s)", r.summary)
        self.assertIn("1 of them security", r.summary)

    def test_exit_5_means_up_to_date(self):
        r = pk.run_check({}, Ctx(Exec({("pkcon", "get-updates"): ("No updates", 5)}), Family.UBUNTU))
        self.assertIs(r.status, Status.OK)

    def test_other_errors_fail(self):
        r = pk.run_check({}, Ctx(Exec({("pkcon", "get-updates"): ("boom", 1)})))
        self.assertIs(r.status, Status.FAILED)

    def test_check_for_updates_includes_packages_on_package_systems(self):
        ex = Exec({("pkcon", "get-updates"): UPDATES, ("flatpak", "--columns=name,application,version"): ""})
        r = software.run_updates({}, Ctx(ex, Family.DEBIAN))
        self.assertIs(r.status, Status.WARNING)
        self.assertNotIn("rpm-ostree", [c[0] for c in ex.calls])
        texts = [str(s) for s in r.sections]
        self.assertTrue(any("4 update(s) available" in t for t in texts))

    def test_check_for_updates_says_unknown_if_packages_cannot_be_checked(self):
        ex = Exec({("pkcon", "get-updates"): ("boom", 1)})
        r = software.run_updates({}, Ctx(ex, Family.FEDORA))
        self.assertIsNot(r.status, Status.OK)


class ThroughTheService(unittest.TestCase):
    def test_preview_runs_only_the_read_only_check(self):
        ex = Exec({("pkcon", "get-updates"): UPDATES})
        svc = service(ex)
        try:
            result, token = svc.preview("maintenance.package_update")
            self.assertTrue(token)
            self.assertTrue(any(isinstance(s, Table) and len(s.rows) == 4 for s in result.sections))
            self.assertEqual(ex.changing(), [])
        finally:
            svc.shutdown()

    def test_nothing_to_update_gives_no_token(self):
        svc = service(Exec({("pkcon", "get-updates"): ("", 5)}))
        try:
            result, token = svc.preview("maintenance.package_update")
            self.assertEqual(token, "")
        finally:
            svc.shutdown()

    def test_confirmed_update_runs_once(self):
        ex = Exec({("pkcon", "get-updates"): UPDATES, ("pkcon", "update"): ("done", 0)})
        svc = service(ex)
        try:
            _r, token = svc.preview("maintenance.package_update")
            result, receipt = svc.run("maintenance.package_update", {}, confirmation=token)
            self.assertIs(result.status, Status.OK)
            self.assertEqual(ex.changing(), [("pkcon", pk.UPDATE_ARGS)])
            with self.assertRaises(OperationRefused):
                svc.run("maintenance.package_update", {}, confirmation=token)
        finally:
            svc.shutdown()

    def test_new_updates_since_preview_stop_the_run(self):
        ex = Exec({("pkcon", "get-updates"): UPDATES})
        svc = service(ex)
        try:
            _r, token = svc.preview("maintenance.package_update")
            ex.answers[("pkcon", "get-updates")] = UPDATES + "Security\tkernel-6.12.5-200.fc41.x86_64 (updates)\n"
            with self.assertRaises(OperationRefused):
                svc.run("maintenance.package_update", {}, confirmation=token)
            self.assertEqual(ex.changing(), [])
        finally:
            svc.shutdown()

    def test_permission_refused_is_reported_plainly(self):
        ex = Exec({("pkcon", "get-updates"): UPDATES, ("pkcon", "update"): ("Not authorized", 1)})
        svc = service(ex, Family.UBUNTU)
        try:
            _r, token = svc.preview("maintenance.package_update")
            result, _ = svc.run("maintenance.package_update", {}, confirmation=token)
            self.assertIs(result.status, Status.FAILED)
            self.assertIn("Permission was not given", result.summary)
        finally:
            svc.shutdown()

    def test_timeout_is_unknown_not_failed(self):
        class Slow(Exec):
            def run(self, name, args, timeout=15):
                r = super().run(name, args, timeout)
                if tuple(args)[-1] == "update":
                    return ExecResult(r.argv, -9, "", "", timed_out=True)
                return r
        r = pk.run_update({}, Ctx(Slow({})))
        self.assertIs(r.status, Status.UNKNOWN)
        self.assertIn("may still be running", r.summary)

    def test_registered_as_moderate_and_not_undoable(self):
        reg = Registry()
        pk.register(reg)
        op = reg.get("maintenance.package_update")
        self.assertIs(op.risk, RiskLevel.MODERATE)
        self.assertEqual(op.reversible.name, "NONE")
        self.assertIs(reg.get("software.package_updates").risk, RiskLevel.READ_ONLY)


if __name__ == "__main__":
    unittest.main()
