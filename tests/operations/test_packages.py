"""Phase 6: PackageKit operations, with a scripted fake executor: nothing real is ever run."""
import unittest
from pathlib import Path

from lcc.backends.exec import ExecResult, ProgramUnavailable
from lcc.core.audit import NullAuditLog
from lcc.core.model import RiskLevel, Status
from lcc.core.registry import Registry
from lcc.core.service import OperationService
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
        self.assertEqual([k for k, _p, _s in rows],
                         ["Security fix", "Bug fix", "Improvement", "Normal", "Held back"])
        self.assertEqual(pk.pending_count(rows), 4)

    def test_two_word_kinds_and_space_separated_lines(self):
        rows = pk.parse_updates("Results:\nBug fix\tbash-5.2 (updates)\nCritical    zlib-1.3 (main)\n")
        self.assertEqual([k for k, _p, _s in rows], ["Bug fix", "Important"])

    def test_nothing_after_results_or_no_results_line(self):
        self.assertEqual(pk.parse_updates("Transaction:\tGetting updates\nResults:\n"), [])
        with self.assertRaises(ValueError):  # no "Results:" at all: not understood, never "up to date"
            pk.parse_updates("Status:\tFinished\n")

    def test_unknown_lines_are_not_guessed(self):
        for bad in ("Results:\nwhat is this\n", "Results:\nSecurity\n", "Results:\nMystery pkg-1 (x)\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pk.parse_updates(bad)



class Arguments(unittest.TestCase):
    def test_the_check_never_asks_for_anything(self):
        self.assertEqual(pk.GET_UPDATES_ARGS, ("--plain", "--noninteractive", "get-updates"))


class Platforms(unittest.TestCase):
    def test_refused_off_package_systems_before_running_anything(self):
        for family in (Family.BAZZITE, Family.FEDORA_ATOMIC, Family.OTHER):
            ex = Exec({("pkcon", "get-updates"): UPDATES})
            ctx = Ctx(ex, family)
            with self.subTest(family=family):
                self.assertIs(pk.run_check({}, ctx).status, Status.UNSUPPORTED)
                self.assertEqual(ex.calls, [])

    def test_image_systems_are_pointed_to_update_the_system(self):
        self.assertIn("Update the System", pk.run_check({}, Ctx(Exec({}), Family.BAZZITE)).summary)

    def test_held_back_updates_are_not_counted_as_pending(self):
        only_held = "Results:\nBlocked\tkernel-6.12 (updates)\n"
        r = pk.run_check({}, Ctx(Exec({("pkcon", "get-updates"): only_held})))
        self.assertIs(r.status, Status.OK)
        self.assertIn("1 update(s) are held back", r.summary)
        r = software.run_updates({}, Ctx(Exec({("pkcon", "get-updates"): only_held}), Family.DEBIAN))
        self.assertTrue(any("Up to date" in str(s) for s in r.sections))

    def test_missing_pkcon_is_unsupported(self):
        r = pk.run_check({}, Ctx(Exec({}, missing={"pkcon"}), Family.DEBIAN))
        self.assertIs(r.status, Status.UNSUPPORTED)


class Check(unittest.TestCase):
    def test_lists_updates_and_counts_security_fixes(self):
        r = pk.run_check({}, Ctx(Exec({("pkcon", "get-updates"): UPDATES})))
        self.assertIs(r.status, Status.WARNING)
        self.assertIn("4 system package update(s)", r.summary)
        self.assertIn("1 of them security", r.summary)
        self.assertIn("1 more are held back", r.summary)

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


class NoUpdateOperation(unittest.TestCase):
    """Withdrawn after the Phase 6 review: pkcon's -y is --noninteractive, which stops Polkit from
    asking and skips showing removals, so there is no package-update operation yet."""

    def test_only_the_read_only_check_is_registered(self):
        reg = Registry()
        pk.register(reg)
        self.assertEqual([op.id for op in reg.all()], ["software.package_updates"])
        self.assertIs(reg.get("software.package_updates").risk, RiskLevel.READ_ONLY)
        self.assertFalse(hasattr(pk, "UPDATE_ARGS"))

    def test_the_check_runs_nothing_that_changes_anything(self):
        ex = Exec({("pkcon", "get-updates"): UPDATES})
        reg = Registry()
        pk.register(reg)
        svc = OperationService(reg, Ctx(ex), NullAuditLog())  # read-only session
        try:
            result, _ = svc.run("software.package_updates")
            self.assertIs(result.status, Status.WARNING)
        finally:
            svc.shutdown()
        self.assertEqual(ex.calls, [("pkcon", pk.GET_UPDATES_ARGS)])
        self.assertEqual(ex.changing(), [])


if __name__ == "__main__":
    unittest.main()
