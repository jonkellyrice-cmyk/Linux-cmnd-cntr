"""Phase 7 review: the self-test, run over the app's real catalogue against a recording fake
computer, never asks for a change, in any session. Every program argument list, D-Bus call,
systemd change request and fresh-password request is recorded and checked."""
import unittest

from lcc.backends.dbus import READ_METHODS
from lcc.backends.exec import ExecResult
from lcc.core.audit import NullAuditLog
from lcc.core.model import RiskLevel
from lcc.core.service import OperationService
from lcc.operations import build_registry
from lcc.platform.detect import Context, Platform
from lcc.platform.profiles import Family
from lcc.selftest import runner

# Subcommands that change something, for every program the app may run.
CHANGING = {"install", "uninstall", "update", "upgrade", "rollback", "cleanup", "deploy", "rebase",
            "reset", "kargs", "repair", "remove", "refresh", "override", "initramfs", "apply-live"}
APP_LINE = "org.example.App\tsystem\tabc123\n"  # fits both flatpak list layouts the app reads


class RecordingExecutor:
    def __init__(self):
        self.calls = []

    def available(self, name):
        return True

    def run(self, name, args=(), timeout=15):
        self.calls.append((name, tuple(args)))
        out = APP_LINE if name == "flatpak" and args and args[0] in ("list", "remote-ls") else ""
        return ExecResult((name, *args), 0, out, "")


class RecordingBus:
    def __init__(self):
        self.calls = []

    def call(self, name, path, interface, method, signature=None, body=()):
        self.calls.append((interface, method))
        return {
            "ListUnits": ([("demo.service", "Demo", "loaded", "active", "running", "", "/x", 0, "", "/")],),
            "ListUnitsFiltered": ([],),
            "ListUnitFiles": ([("/usr/lib/systemd/system/demo.service", "enabled")],),
            "LoadUnit": ("/org/freedesktop/systemd1/unit/demo_2eservice",),
            "GetUnitFileState": ("enabled",),
        }.get(method, ((),))

    def get_property(self, name, path, interface, prop):
        self.calls.append(("org.freedesktop.DBus.Properties", "Get"))
        return "1"

    def get_all(self, name, path, interface):
        self.calls.append(("org.freedesktop.DBus.Properties", "GetAll"))
        return {"Id": "demo.service", "ActiveState": "active", "SubState": "running",
                "LoadState": "loaded", "UnitFileState": "enabled", "FragmentPath": ""}

    def managed_objects(self, name, path):
        self.calls.append(("org.freedesktop.DBus.ObjectManager", "GetManagedObjects"))
        return {}


class Forbidden:
    """Stands in for systemd_control and the fresh-password gate: any use is recorded."""

    def __init__(self):
        self.used = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.used.append(name)
            raise AssertionError(f"{name} was called")
        return record


class RealCatalogue(unittest.TestCase):
    def test_no_change_is_ever_asked_for(self):
        for family in (Family.BAZZITE, Family.UBUNTU):
            for ceiling in (RiskLevel.READ_ONLY, RiskLevel.MODERATE, RiskLevel.HIGH):
                with self.subTest(family=family, ceiling=ceiling):
                    executor, bus, control, auth = RecordingExecutor(), RecordingBus(), Forbidden(), Forbidden()
                    context = Context(executor=executor, system_bus=bus, systemd_control=control, fresh_auth=auth,
                                      platform=Platform(os_id=family.value, os_name="Test", family=family))
                    registry = build_registry()
                    service = OperationService(registry, context, NullAuditLog(), max_risk=ceiling)
                    try:
                        report, _text = runner.run_all(registry, service, context)
                    finally:
                        service.shutdown()
                    self.assertGreater(len(report.checks), 40)
                    self.assertEqual(control.used, [])
                    self.assertEqual(auth.used, [])
                    self.assertEqual(service._pending, {})
                    for interface, method in bus.calls:
                        self.assertIn((interface, method), READ_METHODS)
                    for name, args in executor.calls:
                        words = {a for a in args if not a.startswith("-")}
                        self.assertFalse(words & CHANGING, f"{name} {' '.join(args)}")
                    # The previews were really reached, with values chosen from the fake computer.
                    checks = {c.name: c for c in report.checks}
                    self.assertEqual(checks["Remove an App"].outcome, "works")
                    self.assertEqual(checks["Stop a Service"].outcome, "works")
                    safety = checks["Changes need a confirmation"].why
                    if ceiling is RiskLevel.HIGH:
                        self.assertNotIn("this session does not allow", safety)

if __name__ == "__main__":
    unittest.main()
