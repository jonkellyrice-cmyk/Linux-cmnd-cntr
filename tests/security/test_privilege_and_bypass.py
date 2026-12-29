"""Phase 4 exit criterion: security tests for privilege escalation and policy bypass.

Escalation: the app has no way to gain privileges of its own. It runs no shell or
privilege tool, only one module starts programs, only one module can ask systemd for a
change, and that module can only send five fixed requests about one plain service.

Bypass: the risk policy cannot be got round by the session, a token, an alias, a direct
runner call, the read-only D-Bus client or the UI.
"""
import ast
import time
import unittest
from pathlib import Path
from unittest import mock

from lcc.backends import dbus as dbus_mod
from lcc.backends import exec as ex
from lcc.backends import systemd_control as sc
from lcc.core.audit import NullAuditLog
from lcc.core.model import Effect, Result, RiskLevel, Status
from lcc.core.registry import Category, Operation, Registry, Reversibility
from lcc.core.service import MAX_ENABLED_RISK, OperationRefused, OperationService
from lcc.operations import advanced as adv
from lcc.operations import build_registry
from tests.operations.test_advanced import Ctx, FakeSystemd, advanced_service

LCC = Path(__file__).resolve().parents[2] / "lcc"


def _sources():
    for path in sorted(LCC.rglob("*.py")):
        yield path.relative_to(LCC.parent).as_posix(), ast.parse(path.read_text(), str(path))


class NoEscalationPaths(unittest.TestCase):
    def test_only_the_exec_backend_starts_programs(self):
        banned_calls = {"system", "popen", "spawnl", "spawnv", "spawnve", "execv", "execve", "execvp", "fork",
                        "forkpty", "setuid", "seteuid", "setgid", "setegid"}
        for name, tree in _sources():
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                    for mod in mods:
                        if mod.split(".")[0] in ("subprocess", "pty", "ctypes") and name not in (
                                "lcc/backends/exec.py", "lcc/input/sdl.py"):
                            self.fail(f"{name} imports {mod}")
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os" \
                        and node.attr in banned_calls:
                    self.fail(f"{name} uses os.{node.attr}")

    def test_no_privilege_tool_is_ever_named(self):
        for name, tree in _sources():
            # Search keywords ("systemctl" helps people find service operations) are not commands.
            skip = {id(c) for k in ast.walk(tree) if isinstance(k, ast.keyword) and k.arg == "keywords"
                    for c in ast.walk(k.value)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip:
                    word = node.value.strip()
                    # The one exception: the updater names pkexec (and the allowlist lists its path).
                    allowed = {"lcc/backends/app_update.py": {"pkexec"},
                               "lcc/backends/exec.py": {"pkexec", "/usr/bin/pkexec"}}.get(name, set())
                    self.assertNotIn(word, {"sudo", "pkexec", "su", "doas", "systemctl", "/usr/bin/pkexec",
                                            "/usr/bin/sudo", "/usr/bin/systemctl", "sh", "bash"} - allowed, name)

    def test_exec_allowlist_has_no_shell_privilege_or_service_tool(self):
        self.assertFalse({"sh", "bash", "sudo", "su", "doas", "systemctl", "env", "busctl",
                          "dbus-send", "gdbus"} & set(ex.ALLOWED_PROGRAMS))

    def test_pkexec_runs_only_the_fixed_update_helper_with_a_commit(self):
        """The one use of pkexec: the updater, with its root-owned helper and a full commit ID."""
        from lcc.backends import app_update as au
        self.assertEqual(au.HELPER, "/usr/local/lib/linux-command-center/update-helper")
        calls = []

        class Exec:
            def run(self, name, args, timeout=15):
                calls.append((name, tuple(args)))
                return ex.ExecResult((name, *args), 0, "", "")
        up = au.AppUpdater(executor=Exec())
        commit = "0123456789abcdef0123456789abcdef01234567"
        self.assertEqual(au.HELPER, ex.UPDATE_HELPER)
        up.install(commit)
        self.assertEqual(calls, [("pkexec", (au.HELPER, commit))])
        for bad in ("", "main", commit[:7], commit + "0", "-" + commit[1:], commit.upper(),
                    f"{commit} --help", "../" + commit[3:]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                up.install(bad)
        self.assertEqual(len(calls), 1)

    def test_the_runner_itself_refuses_pkexec_for_anything_else(self):
        """Enforced in Executor.run, before the program is even looked up: no other code holding
        an Executor can use pkexec, however it spells the call."""
        commit = "0123456789abcdef0123456789abcdef01234567"
        name = "pk" + "exec"
        for args in ([], ["/bin/sh"], ["--user", "root", ex.UPDATE_HELPER, commit], [ex.UPDATE_HELPER],
                     [ex.UPDATE_HELPER, "main"], [ex.UPDATE_HELPER, commit, "x"], [ex.UPDATE_HELPER + "x", commit],
                     ["/usr/local/lib/linux-command-center/../../../bin/sh", commit], [ex.UPDATE_HELPER, commit + "\n"]):
            with self.subTest(args=args), self.assertRaises(ex.ExecRefused):
                ex.Executor().run(name, args)
        self.assertEqual(set(ex.ARGUMENT_RULES), {"pkexec"})

    def test_only_the_update_operation_reaches_the_updater(self):
        users = {name for name, tree in _sources()
                 if any(isinstance(n, ast.Attribute) and n.attr == "app_update" for n in ast.walk(tree))}
        self.assertEqual(users, {"lcc/operations/app_update.py"})
        def imports_updater(n):
            if isinstance(n, ast.Import):
                return any(a.name.endswith("app_update") for a in n.names)
            if isinstance(n, ast.ImportFrom):
                return (n.module or "").endswith("app_update") or any(a.name == "app_update" for a in n.names)
            return False
        importers = {name for name, tree in _sources() for n in ast.walk(tree) if imports_updater(n)}
        # lcc/operations/__init__.py imports the operation module (to register it), not the updater.
        self.assertEqual(importers, {"lcc/operations/app_update.py", "lcc/platform/detect.py",
                                     "lcc/operations/__init__.py"})
        strings = {name for name, tree in _sources() for n in ast.walk(tree)
                   if isinstance(n, ast.Constant) and n.value == "app_update"}
        self.assertEqual(strings, set())  # no getattr(ctx, "app_update") side door

    def test_the_update_helper_refuses_anything_but_one_commit(self):
        import shutil
        import subprocess
        helper = LCC.parent / "packaging" / "update-helper"
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not installed")
        for args in ([], ["main"], ["0123456"], ["0123456789abcdef0123456789abcdef01234567", "x"],
                     ["--upload-pack=x"], ["0123456789ABCDEF0123456789ABCDEF01234567"]):
            with self.subTest(args=args):
                r = subprocess.run([bash, str(helper), *args], capture_output=True, text=True, timeout=10)
                self.assertEqual(r.returncode, 2, r.stderr)

    def test_only_service_operations_reach_the_systemd_control(self):
        users = {name for name, tree in _sources()
                 if any(isinstance(n, ast.Attribute) and n.attr == "systemd_control" for n in ast.walk(tree))}
        self.assertEqual(users, {"lcc/operations/advanced.py"})
        importers = {name for name, tree in _sources() for n in ast.walk(tree)
                     if isinstance(n, ast.ImportFrom) and (n.module or "").endswith("systemd_control")}
        self.assertEqual(importers, {"lcc/operations/advanced.py", "lcc/platform/detect.py"})


    # Phase 5: the fresh-password gate is built only by the platform context; the service asks
    # it through the context and nothing else talks to it.
    def test_only_the_context_builds_the_fresh_password_gate(self):
        importers = {name for name, tree in _sources() for n in ast.walk(tree)
                     if isinstance(n, (ast.Import, ast.ImportFrom))
                     and "polkit_gate" in (getattr(n, "module", None) or "") + " ".join(a.name for a in n.names)}
        self.assertEqual(importers, {"lcc/platform/detect.py"})


class PackageKitIsNarrow(unittest.TestCase):
    """Phase 6: pkcon is on the allowlist, but only the PackageKit module runs it, read-only,
    with one fixed argument list and no user input. No operation changes packages with it."""

    def test_only_the_packages_module_names_pkcon(self):
        users = {name for name, tree in _sources() for n in ast.walk(tree)
                 if isinstance(n, ast.Constant) and n.value == "pkcon"}
        self.assertEqual(users, {"lcc/backends/exec.py", "lcc/operations/packages.py"})

    def test_fixed_arguments_only(self):
        from lcc.operations import packages as pk
        tree = ast.parse((LCC / "operations" / "packages.py").read_text())
        # Every call that names "pkcon" (executor.run or run_program) passes GET_UPDATES_ARGS next.
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and any(isinstance(a, ast.Constant) and a.value == "pkcon" for a in n.args)]
        self.assertTrue(calls)
        for call in calls:
            names = [a.value if isinstance(a, ast.Constant) else getattr(a, "id", None) for a in call.args]
            self.assertEqual(names[names.index("pkcon") + 1], "GET_UPDATES_ARGS")
        self.assertEqual(pk.GET_UPDATES_ARGS, ("--plain", "--noninteractive", "get-updates"))
        reg = Registry()
        pk.register(reg)
        self.assertTrue(all(not op.params.params and op.risk is RiskLevel.READ_ONLY for op in reg.all()))

    def test_package_update_services_are_protected(self):
        for unit in ("packagekit.service", "packagekit-offline-update.service", "dnf-makecache.service",
                     "dnf-automatic.service", "apt-daily.service", "apt-daily-upgrade.service",
                     "unattended-upgrades.service", "snapd.service", "snapd.seeded.service",
                     "gdm3.service", "apparmor.service", "dnf5-makecache.service", "dnf5-automatic.service",
                     "fwupd.service", "fwupd-refresh.service"):
            with self.subTest(unit=unit):
                self.assertTrue(adv.is_protected(unit))
        for unit in ("cups.service", "sshd.service", "ssh.service", "ufw.service", "docker.service"):
            with self.subTest(unit=unit):
                self.assertFalse(adv.is_protected(unit))

    def test_debian_and_ubuntu_names_get_the_same_warnings(self):
        self.assertIsNotNone(adv.exposure_warning("start", ["ssh.service"]))
        self.assertIsNotNone(adv.exposure_warning("disable", ["ufw.service"]))
        self.assertIsNone(adv.exposure_warning("restart", ["ufw.service"]))  # re-applies the firewall
        self.assertIsNotNone(adv.exposure_warning("stop", ["networking.service"]))
        self.assertIsNone(adv.exposure_warning("stop", ["ssh.service"]))


class DestructiveStaysOff(unittest.TestCase):
    """Phase 5 ships the framework only. These fail the moment anyone turns something on,
    so that change cannot slip into a pull request unnoticed."""

    def test_approved_list_is_an_empty_literal_in_the_source(self):
        tree = ast.parse((LCC / "core" / "service.py").read_text())
        values = [n.value for n in ast.walk(tree) if isinstance(n, ast.AnnAssign)
                  and getattr(n.target, "id", "") == "DESTRUCTIVE_APPROVED"]
        self.assertEqual(len(values), 1)
        self.assertEqual(ast.dump(values[0]), ast.dump(ast.parse("frozenset()", mode="eval").body))
        assigned = [n for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AugAssign))
                    and "DESTRUCTIVE_APPROVED" in ast.dump(n)]
        self.assertEqual(assigned, [])

    def test_no_destructive_operation_in_the_catalogue(self):
        self.assertFalse([op.id for op in build_registry().all()
                          if op.risk >= RiskLevel.DESTRUCTIVE or op.confirm_phrase is not None])

    def test_no_app_switch_reaches_destructive(self):
        from lcc.ui.app import parse_args, session_ceiling
        for argv in ([], ["--enable-maintenance"], ["--advanced"], ["--advanced", "--enable-maintenance"],
                     ["--destructive"], ["--max-risk=4"]):
            with self.subTest(argv=argv):
                args, _rest = parse_args(argv)
                self.assertLessEqual(session_ceiling(args), RiskLevel.HIGH)

    def test_the_policy_never_remembers_the_password(self):
        import xml.etree.ElementTree as ET
        root = ET.parse(LCC.parent / "data" / "io.github.jonkellyrice.LinuxCommandCenter.policy").getroot()
        actions = root.findall("action")
        self.assertEqual([a.get("id") for a in actions],
                         ["io.github.jonkellyrice.LinuxCommandCenter.confirm-destructive"])
        defaults = {child.tag: child.text for child in actions[0].find("defaults")}
        self.assertEqual(defaults, {"allow_any": "no", "allow_inactive": "no", "allow_active": "auth_admin"})


class SystemdControlIsNarrow(unittest.TestCase):
    def test_only_five_fixed_requests(self):
        seen = {a: sc.build_request(a, "cups.service") for a in ("start", "stop", "restart", "enable", "disable")}
        self.assertEqual({r.method for r in seen.values()},
                         {"StartUnit", "StopUnit", "RestartUnit", "EnableUnitFiles", "DisableUnitFiles"})
        self.assertEqual(seen["start"].body, ("cups.service", "replace"))
        self.assertEqual(seen["enable"].body, (["cups.service"], False, False))  # permanent, never forced
        self.assertEqual(seen["disable"].body, (["cups.service"], False))
        for action in ("kill", "mask", "unmask", "reload", "isolate", "reboot", "poweroff", "StartUnit",
                       "set-property", "", "start "):
            with self.subTest(action=action), self.assertRaises(ValueError):
                sc.build_request(action, "cups.service")

    def test_unit_names_that_are_not_one_plain_service_are_refused(self):
        bad = ["", "-H.service", "--now.service", "cups", "cups.target", "cups.socket", "a b.service",
               "../cups.service", "cups.service\n", "x/y.service", "*.service", "cups.service;reboot",
               "getty@.service", "x" * 300 + ".service", None, 3, ["cups.service"]]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                sc.build_request("stop", value)

    def test_no_answer_is_not_reported_as_unreachable(self):
        # Review finding 1: TimeoutError is an OSError; it must not read as "cannot reach the bus".
        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def send_and_get_reply(self, msg, timeout):
                raise TimeoutError

        with mock.patch.object(sc, "open_dbus_connection", lambda bus: Conn()):
            with self.assertRaises(sc.ControlNoAnswer):
                sc.SystemdControl().change("stop", "cups.service")

    def test_calls_allow_interactive_authorization_and_map_refusals(self):
        from jeepney import new_error
        from jeepney.low_level import MessageFlag
        sent = []

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def send_and_get_reply(self, msg, timeout):
                sent.append(msg)
                return new_error(msg, "org.freedesktop.DBus.Error.AccessDenied", "s", ("Access denied",))

        with mock.patch.object(sc, "open_dbus_connection", lambda bus: Conn()):
            with self.assertRaises(sc.PermissionNotGiven):
                sc.SystemdControl().change("stop", "cups.service")
        msg = sent[0]
        self.assertTrue(msg.header.flags & MessageFlag.allow_interactive_authorization)
        fields = {k.name: v for k, v in msg.header.fields.items()}
        self.assertEqual((fields["destination"], fields["path"], fields["interface"], fields["member"]),
                         ("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                          "org.freedesktop.systemd1.Manager", "StopUnit"))

    def test_read_only_client_refuses_anything_but_reads(self):
        client = dbus_mod.DBusClient()
        for iface, method in (("org.freedesktop.systemd1.Manager", "StartUnit"),
                              ("org.freedesktop.systemd1.Manager", "Reboot"),
                              ("org.freedesktop.DBus.Properties", "Set"),
                              ("org.freedesktop.UDisks2.Block", "Format")):
            with self.subTest(method=method), self.assertRaises(dbus_mod.DBusRefused):
                client.call("org.freedesktop.systemd1", "/org/freedesktop/systemd1", iface, method)


class ProtectedUnits(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSystemd()
        self.svc = advanced_service(self.fake)

    def tearDown(self):
        self.svc.shutdown()

    def test_protected_units_are_refused_by_name_and_by_alias(self):
        for name in ("sddm.service", "display-manager.service"):
            for action in ("stop", "restart", "disable"):
                with self.subTest(name=name, action=action):
                    r, token = self.svc.preview(f"advanced.service_{action}", {"unit": name})
                    self.assertEqual(token, "")
                    self.assertIn("essential", r.summary)
        self.assertEqual(self.fake.changes, [])

    def test_runner_refuses_protected_units_even_when_called_directly(self):
        ctx = Ctx(self.fake)
        for action in ("start", "stop", "restart", "enable", "disable"):
            with self.subTest(action=action):
                r = adv._make_run(action)({"unit": "display-manager.service"}, ctx)
                self.assertIs(r.status, Status.FAILED)
        self.assertEqual(self.fake.changes, [])

    def test_protected_list_covers_what_the_session_and_permissions_depend_on(self):
        for name in ("dbus.service", "dbus-broker.service", "polkit.service", "systemd-logind.service",
                     "systemd-journald.service", "sddm.service", "gdm.service", "display-manager.service",
                     "rpm-ostreed.service", "user@1000.service", "getty@tty1.service", "uupd.service",
                     "bootc-fetch-apply-updates.service", "greenboot-healthcheck.service"):
            self.assertTrue(adv.is_protected(name), name)
        for name in ("cups.service", "dbus-org.bluez.service"):  # D-Bus aliases of ordinary services (review)
            self.assertFalse(adv.is_protected(name), name)

    def test_alias_of_a_protected_unit_is_refused(self):
        # Changed after the Phase 4 review: there is no "dbus-" prefix any more; an alias such as
        # dbus-org.freedesktop.login1.service is refused because the unit it names is protected.
        self.fake.aliases["dbus-org.freedesktop.login1.service"] = "systemd-logind.service"
        self.fake.units["systemd-logind.service"] = {**self.fake.units["cups.service"], "Id": "systemd-logind.service",
                                                     "Names": ["systemd-logind.service",
                                                               "dbus-org.freedesktop.login1.service"]}
        r, token = self.svc.preview("advanced.service_stop", {"unit": "dbus-org.freedesktop.login1.service"})
        self.assertEqual(token, "")
        self.assertIn("essential", r.summary)


class PolicyBypass(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSystemd()

    def test_high_is_refused_below_advanced_mode(self):
        for ceiling in (RiskLevel.READ_ONLY, RiskLevel.LOW, RiskLevel.MODERATE):
            svc = advanced_service(self.fake, ceiling)
            try:
                for op in svc.registry.all():
                    with self.subTest(ceiling=ceiling, op=op.id):
                        with self.assertRaises(OperationRefused):
                            svc.preview(op.id, {"unit": "cups.service"})
                        with self.assertRaises(OperationRefused):
                            svc.run(op.id, {"unit": "cups.service"})
                        with self.assertRaises(OperationRefused):
                            svc.options(op.id)
            finally:
                svc.shutdown()
        self.assertEqual(self.fake.changes, [])

    def test_maintenance_switch_alone_does_not_allow_high(self):
        from lcc.ui.app import parse_args, session_ceiling
        self.assertIs(session_ceiling(parse_args(["--enable-maintenance"])[0]), RiskLevel.MODERATE)
        self.assertIs(session_ceiling(parse_args([])[0]), RiskLevel.READ_ONLY)
        self.assertIs(session_ceiling(parse_args(["--advanced"])[0]), RiskLevel.HIGH)
        # Unknown switches are left for Qt and never raise the ceiling.
        self.assertIs(session_ceiling(parse_args(["--max-risk=4", "--destructive", "--maintenance"])[0]),
                      RiskLevel.READ_ONLY)
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):  # a value on a switch: refuse to start
            parse_args(["--advanced=no"])

    def test_tokens_cannot_be_reused_or_moved(self):
        svc = advanced_service(self.fake)
        try:
            _r, token = svc.preview("advanced.service_stop", {"unit": "cups.service"})
            for op_id, params in (("advanced.service_restart", {"unit": "cups.service"}),
                                  ("advanced.service_stop", {"unit": "bluetooth.service"})):
                with self.subTest(op=op_id, params=params), self.assertRaises(OperationRefused):
                    svc.run(op_id, params, confirmation=token)
            # A refused attempt spends the token: it cannot then be used for the right thing either.
            with self.assertRaises(OperationRefused):
                svc.run("advanced.service_stop", {"unit": "cups.service"}, confirmation=token)
            self.assertEqual(self.fake.changes, [])
        finally:
            svc.shutdown()

    def test_change_between_preview_and_run_is_refused(self):
        svc = advanced_service(self.fake)
        try:
            _r, token = svc.preview("advanced.service_stop", {"unit": "cups.service"})
            self.fake.units["cups.service"]["SubState"] = "reloading"  # something else touched it
            with self.assertRaises(OperationRefused):
                svc.run("advanced.service_stop", {"unit": "cups.service"}, confirmation=token)
            self.assertEqual(self.fake.changes, [])
        finally:
            svc.shutdown()

    def test_expired_token_is_refused(self):
        svc = advanced_service(self.fake)
        try:
            _r, token = svc.preview("advanced.service_stop", {"unit": "cups.service"})
            with mock.patch("lcc.core.service.time.monotonic", return_value=time.monotonic() + 601):
                with self.assertRaises(OperationRefused):
                    svc.run("advanced.service_stop", {"unit": "cups.service"}, confirmation=token)
            self.assertEqual(self.fake.changes, [])
        finally:
            svc.shutdown()

    def test_destructive_is_refused_by_every_session_and_none_exists(self):
        self.assertIs(MAX_ENABLED_RISK, RiskLevel.HIGH)
        self.assertFalse([op.id for op in build_registry().all() if op.risk >= RiskLevel.DESTRUCTIVE])
        reg = Registry()
        ran = []
        reg.register(Operation("t.wipe", "Wipe", Category.ADVANCED, "s", RiskLevel.DESTRUCTIVE,
                               (Effect.CHANGES_SERVICES,), lambda p, c: ran.append(1) or Result(Status.OK, "x"),
                               reversible=Reversibility.NONE, preview=lambda p, c: Result(Status.OK, "p"),
                               fingerprint=lambda p, c: "f", undo_hint="none",
                               confirm_phrase=lambda p, c: "wipe"))
        with self.assertRaises(ValueError):
            OperationService(reg, None, NullAuditLog(), max_risk=RiskLevel.DESTRUCTIVE)
        svc = OperationService(reg, None, NullAuditLog(), max_risk=RiskLevel.HIGH)
        try:
            with self.assertRaises(OperationRefused):
                svc.preview("t.wipe")
            with self.assertRaises(OperationRefused):
                svc.run("t.wipe")
        finally:
            svc.shutdown()
        self.assertEqual(ran, [])

    def test_session_ceiling_is_fixed(self):
        svc = advanced_service(self.fake, RiskLevel.MODERATE)
        try:
            with self.assertRaises(AttributeError):
                svc.max_risk = RiskLevel.HIGH
            self.assertIs(svc.max_risk, RiskLevel.MODERATE)
        finally:
            svc.shutdown()

    def test_refusals_are_audited(self):
        reg = Registry()
        adv.register(reg)
        audit = NullAuditLog()
        svc = OperationService(reg, Ctx(self.fake), audit, max_risk=RiskLevel.MODERATE)
        try:
            with self.assertRaises(OperationRefused):
                svc.run("advanced.service_stop", {"unit": "cups.service"})
        finally:
            svc.shutdown()
        self.assertTrue(audit.receipts and audit.receipts[-1].refused)


if __name__ == "__main__":
    unittest.main()
