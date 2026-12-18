"""Phase 4 service operations, against a fake systemd: previews, outcomes and refusals.
Nothing here touches a real service."""
import unittest

from lcc.backends.dbus import DBusUnavailable
from lcc.backends.systemd_control import PermissionNotGiven
from lcc.core.audit import NullAuditLog
from lcc.core.model import RiskLevel, Status
from lcc.core.registry import Registry
from lcc.core.service import OperationService
from lcc.operations import advanced as adv


def unit(name, active="inactive", sub="dead", load="loaded", names=None, **extra):
    props = {"Id": name, "Names": names or [name], "Description": f"{name} demo", "LoadState": load,
             "ActiveState": active, "SubState": sub, "FragmentPath": f"/usr/lib/systemd/system/{name}",
             "RequiredBy": [], "WantedBy": [], "RefuseManualStart": False, "RefuseManualStop": False}
    props.update(extra)
    return props


class FakeSystemd:
    """The read-only bus and the control client in one: a tiny model of systemd."""

    def __init__(self):
        self.units = {"cups.service": unit("cups.service", "active", "running"),
                      "bluetooth.service": unit("bluetooth.service"),
                      "sddm.service": unit("sddm.service", "active", "running",
                                           names=["sddm.service", "display-manager.service"])}
        self.file_state = {"cups.service": "enabled", "bluetooth.service": "disabled", "sddm.service": "enabled"}
        self.aliases = {"display-manager.service": "sddm.service"}
        self.changes, self.deny, self.fail_start = [], False, False

    def _resolve(self, name):
        return self.aliases.get(name, name)

    # read-only bus
    def call(self, name, path, interface, method, signature=None, body=()):
        if method == "LoadUnit":
            return (f"/unit/{body[0]}",)
        if method == "GetUnitFileState":
            return (self.file_state.get(self._resolve(body[0]), "not-found"),)
        if method == "ListUnits":
            return ([(n, u["Description"]) for n, u in self.units.items()],)
        if method == "ListUnitFiles":
            return ([(f"/usr/lib/systemd/system/{n}", s) for n, s in self.file_state.items()]
                    + [("/usr/lib/systemd/system/getty@.service", "static"),
                       ("/usr/lib/systemd/system/systemd-logind.service", "static")],)
        raise DBusUnavailable(method)

    def get_all(self, name, path, interface):
        n = self._resolve(path.rsplit("/", 1)[-1])
        return dict(self.units.get(n, unit(n, load="not-found")))

    # control
    def change(self, action, name):
        if self.deny:
            raise PermissionNotGiven("org.freedesktop.DBus.Error.AccessDenied")
        self.changes.append((action, name))
        u = self.units[self._resolve(name)]
        if action in ("start", "restart"):
            u["ActiveState"], u["SubState"] = ("failed", "failed") if self.fail_start else ("active", "running")
        elif action == "stop":
            u["ActiveState"], u["SubState"] = "inactive", "dead"
        elif action == "enable":
            self.file_state[name] = "enabled"
        elif action == "disable":
            self.file_state[name] = "disabled"
        return ()


class Ctx:
    def __init__(self, fake):
        self.system_bus = fake
        self.systemd_control = fake


def advanced_service(fake, ceiling=RiskLevel.HIGH):
    reg = Registry()
    adv.register(reg)
    return OperationService(reg, Ctx(fake), NullAuditLog(), max_risk=ceiling)


class Previews(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSystemd()
        self.ctx = Ctx(self.fake)

    def preview(self, action, name):
        return adv._make_preview(action)({"unit": name}, self.ctx)

    def test_stop_preview_describes_the_change(self):
        r = self.preview("stop", "cups.service")
        self.assertIs(r.status, Status.WARNING)
        pairs = dict(r.sections[0].pairs)
        self.assertIn("stops now", pairs["What happens"])
        self.assertEqual(pairs["Starts at startup"], "enabled")

    def test_nothing_to_do_is_not_offered(self):
        for action, name in (("start", "cups.service"), ("stop", "bluetooth.service"),
                             ("enable", "cups.service"), ("disable", "bluetooth.service")):
            with self.subTest(action=action):
                r = self.preview(action, name)
                self.assertIs(r.status, Status.FAILED)
                self.assertIn("Nothing to do", r.summary)

    def test_missing_and_masked_units(self):
        self.assertIn("not installed", self.preview("start", "nope.service").summary)
        self.fake.units["x.service"] = unit("x.service", load="masked")
        self.assertIn("masked", self.preview("start", "x.service").summary)

    def test_static_unit_cannot_be_enabled(self):
        self.fake.file_state["bluetooth.service"] = "static"
        self.assertIn("cannot be switched on", self.preview("enable", "bluetooth.service").summary)

    def test_choices_leave_out_protected_and_template_units(self):
        names = [n for n, _l in adv.unit_choices(self.ctx)["unit"]]
        self.assertEqual(names, ["bluetooth.service", "cups.service"])


class Runs(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSystemd()
        self.svc = advanced_service(self.fake)

    def tearDown(self):
        self.svc.shutdown()

    def confirmed(self, action, name):
        _r, token = self.svc.preview(f"advanced.service_{action}", {"unit": name})
        self.assertTrue(token)
        return self.svc.run(f"advanced.service_{action}", {"unit": name}, confirmation=token)[0]

    def test_each_action_reports_the_new_state(self):
        cases = (("stop", "cups.service", "is stopped"), ("start", "cups.service", "is running"),
                 ("restart", "cups.service", "is running"), ("disable", "cups.service", "no longer start"),
                 ("enable", "cups.service", "will start at startup"))
        for action, name, words in cases:
            with self.subTest(action=action):
                r = self.confirmed(action, name)
                self.assertIs(r.status, Status.OK, r.summary)
                self.assertIn(words, r.summary)
                self.assertEqual(r.sections[-1].title, "Receipt")
        self.assertEqual([a for a, _n in self.fake.changes], ["stop", "start", "restart", "disable", "enable"])

    def test_failed_start_is_reported(self):
        self.fake.fail_start = True
        r = self.confirmed("start", "bluetooth.service")
        self.assertIs(r.status, Status.FAILED)
        self.assertIn("Show Logs", r.summary)

    def test_permission_refused_changes_nothing(self):
        self.fake.deny = True
        r = self.confirmed("stop", "cups.service")
        self.assertIs(r.status, Status.FAILED)
        self.assertIn("Permission was not given", r.summary)
        self.assertEqual(self.fake.units["cups.service"]["ActiveState"], "active")


if __name__ == "__main__":
    unittest.main()
