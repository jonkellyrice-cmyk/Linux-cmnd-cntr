"""Phase 3 maintenance operations, with a scripted fake executor: nothing real is ever run.

Checks argument building, parsing, previews, fingerprints, and the whole preview ->
confirm -> run path through OperationService, including that a preview only ever
runs read-only commands and that a change between preview and run stops the run.
"""
import json
import unittest
from pathlib import Path

from lcc.backends.exec import ExecResult
from lcc.core.audit import NullAuditLog
from lcc.core.model import RiskLevel, Status
from lcc.core.params import ParamError
from lcc.core.registry import Registry
from lcc.core.service import OperationRefused, OperationService
from lcc.operations import maintenance as m
from lcc.platform.detect import Platform
from lcc.platform.profiles import Family

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
STATUS = (FIXTURES / "rpm_ostree_status.json").read_text()
# Commands that change something. A preview or fingerprint must never run one.
CHANGING = {("flatpak", "update"), ("flatpak", "install"), ("flatpak", "uninstall"),
            ("rpm-ostree", "upgrade"), ("rpm-ostree", "rollback"), ("rpm-ostree", "cleanup")}

INSTALLED = "org.mozilla.firefox\tsystem\tc0ffee\norg.gimp.GIMP\tuser\tbeef01\norg.gimp.GIMP\tsystem\tbeef02\n"
REMOTE_INFO = "Firefox - Web Browser\n\n     ID: org.mozilla.firefox\nVersion: 129.0\n Download: 90 MB\n"


class Scripted:
    """Answers by (program, first argument); records every call."""

    def __init__(self, answers):
        self.answers, self.calls = dict(answers), []

    def run(self, name, args, timeout=15):
        args = tuple(args)
        self.calls.append((name, args))
        out = self.answers.get((name, args[0]), "")
        code = 0
        if isinstance(out, tuple):
            out, code = out
        return ExecResult((f"/usr/bin/{name}", *args), code, out, "")

    def changing_calls(self):
        return [c for c in self.calls if (c[0], c[1][0]) in CHANGING]


class Ctx:
    def __init__(self, executor, family=Family.BAZZITE):
        self.executor = executor
        self.platform = Platform(family=family)  # Phase 6: rpm-ostree operations need an image-based system


def service(executor):
    reg = Registry()
    m.register(reg)
    return OperationService(reg, Ctx(executor), NullAuditLog(), max_risk=RiskLevel.MODERATE)


class Arguments(unittest.TestCase):
    def test_ids_come_after_double_dash(self):
        for args in (m.install_args("org.a.b"), m.remote_info_args("org.a.b"),
                     m.uninstall_args("org.a.b", "Just me")):
            with self.subTest(args=args):
                self.assertEqual(args[-1], "org.a.b")
                self.assertLess(args.index("--"), args.index("org.a.b"))

    def test_flatpak_never_runs_noninteractive(self):
        # --noninteractive would also stop Polkit from asking, so system changes would just fail.
        for args in (m.update_apps_args(), m.install_args("org.a.b"), m.uninstall_args("org.a.b", "All users")):
            with self.subTest(args=args):
                self.assertNotIn("--noninteractive", args)
                self.assertIn("-y", args)

    def test_scope_maps_to_one_installation(self):
        self.assertIn("--system", m.uninstall_args("org.a.b", "All users"))
        self.assertIn("--user", m.uninstall_args("org.a.b", "Just me"))
        with self.assertRaises(ParamError):
            m.REMOVE_PARAMS.validate({"app": "org.a.b", "scope": "--system"})

    def test_install_is_system_wide_from_flathub_only(self):
        self.assertEqual(m.install_args("org.a.b"), ("install", "-y", "--system", "--", "flathub", "org.a.b"))

    def test_app_parameter_rejects_options_and_paths(self):
        for bad in ("--help", "-y", "org/a/b", "org.a", "org.a.b c", "../org.a.b"):
            with self.subTest(value=bad), self.assertRaises(ParamError):
                m.INSTALL_PARAMS.validate({"app": bad})


class Parsing(unittest.TestCase):
    def test_installed(self):
        got = m.parse_installed(INSTALLED)
        self.assertEqual(got[("org.gimp.GIMP", "Just me")], "beef01")
        self.assertEqual(got[("org.gimp.GIMP", "All users")], "beef02")

    def test_rollback_with_waiting_update_goes_to_previous(self):
        # Staged 1215, running 1208, previous 1201 (Bazzite after an automatic update):
        # rpm-ostree makes the first deployment after the running one the default.
        target, what = m.rollback_target(json.loads(STATUS))
        self.assertEqual(target["version"], "42.20261201")
        self.assertIn("previous version", what)
        self.assertIn("waiting for a restart is not used", what)

    def test_rollback_with_waiting_update_and_no_previous_cancels_it(self):
        data = json.loads(STATUS)
        data["deployments"] = data["deployments"][:2]
        target, what = m.rollback_target(data)
        self.assertTrue(target["booted"])
        self.assertIn("cancelled", what)

    def test_rollback_without_waiting_update_goes_to_previous(self):
        data = json.loads(STATUS)
        data["deployments"] = data["deployments"][1:]
        target, what = m.rollback_target(data)
        self.assertEqual(target["checksum"], "ccc")
        self.assertIn("previous version", what)
        self.assertNotIn("waiting", what)

    def test_rollback_with_nothing_to_go_back_to(self):
        data = json.loads(STATUS)
        data["deployments"] = [data["deployments"][1]]
        self.assertIsNone(m.rollback_target(data)[0])


class Previews(unittest.TestCase):
    def test_update_apps_preview_lists_updates(self):
        ex = Scripted({("flatpak", "remote-ls"): "Firefox\torg.mozilla.firefox\t129.0\tstable\n"})
        r = m.preview_update_apps({}, Ctx(ex))
        self.assertIs(r.status, Status.WARNING)
        self.assertEqual(r.sections[0].rows[0][1], "org.mozilla.firefox")

    def test_update_apps_preview_when_nothing_to_do(self):
        r = m.preview_update_apps({}, Ctx(Scripted({("flatpak", "remote-ls"): ""})))
        self.assertIs(r.status, Status.OK)
        self.assertIn("up to date", r.summary)

    def test_install_preview_refuses_installed_app(self):
        r = m.preview_install({"app": "org.mozilla.firefox"}, Ctx(Scripted({("flatpak", "list"): INSTALLED})))
        self.assertIs(r.status, Status.FAILED)

    def test_install_preview_shows_details(self):
        ex = Scripted({("flatpak", "list"): "", ("flatpak", "remote-info"): REMOTE_INFO})
        r = m.preview_install({"app": "org.mozilla.firefox"}, Ctx(ex))
        self.assertIs(r.status, Status.OK)
        self.assertIn("Firefox", r.summary)

    def test_remove_preview_names_the_other_installation(self):
        r = m.preview_remove({"app": "org.mozilla.firefox", "scope": "Just me"},
                             Ctx(Scripted({("flatpak", "list"): INSTALLED})))
        self.assertIs(r.status, Status.FAILED)
        self.assertIn("All users", r.summary)

    def test_system_update_preview_refuses_during_a_transaction(self):
        data = json.loads(STATUS)
        data["transaction"] = ["upgrade", "/org/projectatomic/rpmostree1/x"]
        r = m.preview_system_update({}, Ctx(Scripted({("rpm-ostree", "status"): json.dumps(data)})))
        self.assertIs(r.status, Status.FAILED)

    def test_choices_drop_invalid_ids(self):
        ex = Scripted({("flatpak", "remote-ls"): "org.mozilla.firefox\tFirefox\n-bad.id.x\tBad\nnoreverse\tX\n"})
        self.assertEqual(m.install_choices(Ctx(ex)), {"app": [("org.mozilla.firefox", "Firefox (org.mozilla.firefox)")]})


class ThroughTheService(unittest.TestCase):
    def test_previews_and_fingerprints_run_only_read_only_commands(self):
        ex = Scripted({("flatpak", "list"): INSTALLED, ("flatpak", "remote-info"): REMOTE_INFO,
                       ("flatpak", "remote-ls"): "x\torg.a.b\t1\tstable\n", ("rpm-ostree", "status"): STATUS})
        svc = service(ex)
        cases = {"maintenance.update_apps": {}, "maintenance.install_app": {"app": "org.example.App"},
                 "maintenance.remove_app": {"app": "org.gimp.GIMP", "scope": "Just me"},
                 "maintenance.system_update": {}, "maintenance.system_rollback": {}}
        for op_id, params in cases.items():
            with self.subTest(op=op_id):
                _r, token = svc.preview(op_id, params)
                self.assertTrue(token)
        self.assertEqual(ex.changing_calls(), [])

    def test_confirmed_update_runs_once_with_receipt(self):
        ex = Scripted({("rpm-ostree", "status"): STATUS, ("rpm-ostree", "upgrade"): "Staging deployment...done\n"})
        svc = service(ex)
        _r, token = svc.preview("maintenance.system_update")
        result, receipt = svc.run("maintenance.system_update", {}, confirmation=token)
        self.assertIs(result.status, Status.OK)
        self.assertIn("Restart", result.summary)
        self.assertEqual(result.sections[-1].title, "Receipt")
        self.assertEqual(ex.changing_calls(), [("rpm-ostree", ("upgrade",))])
        self.assertTrue(receipt.extra["confirmed"])

    def test_change_after_preview_stops_the_run(self):
        ex = Scripted({("rpm-ostree", "status"): STATUS})
        svc = service(ex)
        _r, token = svc.preview("maintenance.system_rollback")
        changed = json.loads(STATUS)
        changed["deployments"] = changed["deployments"][1:]  # the waiting update went away
        ex.answers[("rpm-ostree", "status")] = json.dumps(changed)
        with self.assertRaises(OperationRefused):
            svc.run("maintenance.system_rollback", {}, confirmation=token)
        self.assertEqual(ex.changing_calls(), [])

    def test_no_update_available_is_reported_plainly(self):
        ex = Scripted({("rpm-ostree", "status"): STATUS, ("rpm-ostree", "upgrade"): "No upgrade available.\n"})
        svc = service(ex)
        _r, token = svc.preview("maintenance.system_update")
        result, _ = svc.run("maintenance.system_update", {}, confirmation=token)
        self.assertIn("No newer system version", result.summary)

    def test_clean_cache_is_low_and_runs_without_confirmation(self):
        ex = Scripted({})
        svc = service(ex)
        self.assertIs(svc.registry.get("maintenance.clean_cache").risk, RiskLevel.LOW)
        result, _ = svc.run("maintenance.clean_cache")
        self.assertIs(result.status, Status.OK)
        self.assertEqual(ex.changing_calls(), [("rpm-ostree", ("cleanup", "--repomd"))])

    def test_read_only_session_refuses_every_maintenance_operation(self):
        ex = Scripted({("rpm-ostree", "status"): STATUS})
        reg = Registry()
        m.register(reg)
        svc = OperationService(reg, Ctx(ex), NullAuditLog(), max_risk=RiskLevel.READ_ONLY)
        for op in reg.all():
            with self.subTest(op=op.id), self.assertRaises(OperationRefused):
                svc.run(op.id, {"app": "org.a.b", "scope": "All users"} if op.id == "maintenance.remove_app"
                        else {"app": "org.a.b"} if op.id == "maintenance.install_app" else {})
        self.assertEqual(ex.calls, [])

    def test_failed_program_is_an_honest_failure(self):
        ex = Scripted({("flatpak", "remote-ls"): "", ("flatpak", "update"): ("", 1)})
        svc = service(ex)
        _r, token = svc.preview("maintenance.update_apps")
        result, _ = svc.run("maintenance.update_apps", {}, confirmation=token)
        self.assertIs(result.status, Status.FAILED)


class OtherPlatforms(unittest.TestCase):
    """Phase 6: rpm-ostree operations refuse on every system that is not image-based, before
    any program runs, and say what to use instead."""

    def test_refused_without_running_anything(self):
        for family in (Family.FEDORA, Family.UBUNTU, Family.DEBIAN, Family.OTHER):
            ex = Scripted({("rpm-ostree", "status"): STATUS})
            ctx = Ctx(ex, family)
            for fn in (m.preview_system_update, m.run_system_update, m.preview_system_rollback,
                       m.run_system_rollback, m.run_clean_cache):
                with self.subTest(family=family, fn=fn.__name__):
                    self.assertIs(fn({}, ctx).status, Status.UNSUPPORTED)
            with self.assertRaises(RuntimeError):
                m.fingerprint_system({}, ctx)
            self.assertEqual(ex.calls, [])

    def test_package_systems_are_pointed_to_the_package_update(self):
        r = m.preview_system_update({}, Ctx(Scripted({}), Family.UBUNTU))
        self.assertIn("Check for System Package Updates", r.summary)

    def test_no_preview_token_and_no_run_through_the_service(self):
        ex = Scripted({("rpm-ostree", "status"): STATUS})
        reg = Registry()
        m.register(reg)
        svc = OperationService(reg, Ctx(ex, Family.FEDORA), NullAuditLog(), max_risk=RiskLevel.MODERATE)
        try:
            result, token = svc.preview("maintenance.system_update")
            self.assertEqual(token, "")
            with self.assertRaises(OperationRefused):
                svc.run("maintenance.system_update", {}, confirmation=token)
            result, _ = svc.run("maintenance.clean_cache")
            self.assertIs(result.status, Status.UNSUPPORTED)
        finally:
            svc.shutdown()
        self.assertEqual(ex.changing_calls(), [])



class TimeoutsOfChanges(unittest.TestCase):  # audit 2026-12-27
    def test_a_change_that_runs_out_of_time_is_unknown_not_failed(self):
        from lcc.backends.exec import ExecResult
        from lcc.operations._common import run_program

        class Slow:
            def run(self, name, args, timeout):
                return ExecResult((name, *args), -9, "", "", timed_out=True)
        ctx = Ctx(Slow())
        changing = run_program(ctx, "rpm-ostree", ("upgrade",), lambda r: None, timeout=5, changes=True)
        self.assertIs(changing.status, Status.UNKNOWN)
        self.assertIn("Check before trying again", changing.summary)
        reading = run_program(ctx, "rpm-ostree", ("status",), lambda r: None, timeout=5)
        self.assertIs(reading.status, Status.FAILED)


if __name__ == "__main__":
    unittest.main()
