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
        self.files = FakeFiles()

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
            if name == "bluetooth.service":  # as on a real system: enabling adds a D-Bus alias
                u["Names"] = ["bluetooth.service", "dbus-org.bluez.service"]
        elif action == "disable":
            self.file_state[name] = "disabled"
        return ()


class FakeFiles:
    """Unit files by path; a plain [Install] section unless a test sets another."""

    def __init__(self):
        self.texts = {}

    def read(self, path):
        return self.texts.get(path, "[Unit]\nDescription=x\n[Install]\nWantedBy=multi-user.target\n")


class Ctx:
    def __init__(self, fake):
        self.system_bus = fake
        self.systemd_control = fake
        self.files = fake.files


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


class ReviewFindings(unittest.TestCase):
    """Phase 4 independent review, findings 1-3 and 5."""

    def setUp(self):
        self.fake = FakeSystemd()
        self.ctx = Ctx(self.fake)
        self.svc = advanced_service(self.fake)

    def tearDown(self):
        self.svc.shutdown()

    def preview(self, action, name):
        return adv._make_preview(action)({"unit": name}, self.ctx)

    def test_app_can_undo_its_own_enable_despite_dbus_alias(self):  # finding 2
        for action in ("enable", "disable"):
            _r, token = self.svc.preview(f"advanced.service_{action}", {"unit": "bluetooth.service"})
            self.assertTrue(token, action)
            r, _ = self.svc.run(f"advanced.service_{action}", {"unit": "bluetooth.service"}, confirmation=token)
            self.assertIs(r.status, Status.OK, r.summary)
        self.assertEqual([a for a, _n in self.fake.changes], ["enable", "disable"])

    def test_update_and_reboot_services_are_protected(self):  # finding 3
        for name in ("uupd.service", "bootc-fetch-apply-updates.service", "rpm-ostreed-automatic.service",
                     "greenboot-healthcheck.service", "ublue-update.service"):
            self.fake.units[name] = unit(name)
            self.fake.file_state[name] = "disabled"
            for action in ("start", "enable"):
                with self.subTest(name=name, action=action):
                    self.assertIn("essential", self.preview(action, name).summary)
        self.assertEqual(adv.unit_choices(self.ctx)["unit"], [("bluetooth.service", "bluetooth.service — bluetooth.service demo"),
                                                              ("cups.service", "cups.service — cups.service demo")])

    def test_knock_on_effects_on_protected_units_are_refused(self):  # finding 5
        self.fake.units["cups.service"]["RequiredBy"] = ["sddm.service"]
        for action in ("stop", "restart"):
            with self.subTest(action=action):
                r = self.preview(action, "cups.service")
                self.assertIs(r.status, Status.FAILED)
                self.assertIn("would also stop sddm.service", r.summary)
        self.fake.units["bluetooth.service"]["Conflicts"] = ["display-manager.service"]
        self.assertIn("would stop display-manager.service", self.preview("start", "bluetooth.service").summary)

    def test_install_section_reaching_protected_units_is_refused(self):  # finding 5
        path = self.fake.units["bluetooth.service"]["FragmentPath"]
        for text in ("[Install]\nAlso=polkit.service\n", "[Install]\nAlias=display-manager.service\n",
                     "[Install]\nAlso=foo@%i.service\n"):
            with self.subTest(text=text):
                self.fake.files.texts[path] = text
                r = self.preview("enable", "bluetooth.service")
                self.assertIs(r.status, Status.FAILED)
                self.assertIn("would also change", r.summary)
        self.fake.files.texts[path] = None  # unreadable: refused, not guessed
        self.assertIn("could not be read", self.preview("enable", "bluetooth.service").summary)
        self.assertEqual(self.fake.changes, [])

    def test_remote_access_and_network_changes_get_a_stronger_warning(self):  # finding 6, owner's choice
        for name, state in (("sshd.service", "disabled"), ("firewalld.service", "enabled"),
                            ("NetworkManager.service", "enabled")):
            self.fake.units[name] = unit(name, "active" if state == "enabled" else "inactive",
                                         "running" if state == "enabled" else "dead")
            self.fake.file_state[name] = state
        for action, name, words in (("enable", "sshd.service", "remote login"), ("start", "sshd.service", "log in"),
                                    ("stop", "firewalld.service", "firewall"),
                                    ("disable", "NetworkManager.service", "Network and internet")):
            with self.subTest(action=action, name=name):
                r = self.preview(action, name)
                self.assertIs(r.status, Status.WARNING)
                self.assertIn(words, r.summary)
                self.assertEqual(r.sections[0].pairs[0][0], "⚠ Warning")
        self.assertNotIn("Warning", dict(self.preview("stop", "sshd.service").sections[0].pairs)
                         if self.preview("stop", "sshd.service").sections else {})

    def test_parse_install(self):
        text = "[Unit]\nAlso=x.service\n[Install]\n# Also=y.service\nAlso=a.service b.socket\nAlias=c.service\n"
        self.assertEqual(adv.parse_install(text), (["a.service", "b.socket"], ["c.service"], []))
        self.assertEqual(adv.parse_install("[Install]\nWantedBy=multi-user.target\nRequiredBy=sddm.service\n")[2],
                         ["multi-user.target", "sddm.service"])

    def test_chains_and_other_carriers_reaching_protected_units_are_refused(self):  # audit 2026-12-27
        f = self.fake
        # A chain: cups is required by middle.service, which a protected unit requires.
        f.units["middle.service"] = unit("middle.service", "active", "running", RequiredBy=["sddm.service"])
        f.units["cups.service"]["RequiredBy"] = ["middle.service"]
        self.assertIn("would also stop sddm.service", self.preview("stop", "cups.service").summary)
        f.units["cups.service"]["RequiredBy"] = []
        for key in ("RequisiteOf", "PropagatesStopTo"):
            with self.subTest(key=key):
                f.units["cups.service"][key] = ["sddm.service"]
                self.assertIn("would also stop sddm.service", self.preview("stop", "cups.service").summary)
                f.units["cups.service"][key] = []
        # A stop goes on through an inactive middle unit (systemd's stop jobs do); a restart does not.
        f.units["middle.service"]["ActiveState"] = "inactive"
        f.units["cups.service"]["RequiredBy"] = ["middle.service"]
        self.assertIn("would also stop sddm.service", self.preview("stop", "cups.service").summary)
        self.assertIs(self.preview("restart", "cups.service").status, Status.WARNING)
        # A protected unit that is not running is not stopped, so it does not count.
        f.units["sddm.service"]["ActiveState"] = "inactive"
        self.assertIs(self.preview("stop", "cups.service").status, Status.WARNING)
        f.units["sddm.service"]["ActiveState"] = "active"
        f.units["cups.service"]["RequiredBy"] = []
        # A start pulls in what it requires; only inactive units are really started.
        f.units["rpm-ostreed-automatic.service"] = unit("rpm-ostreed-automatic.service")
        f.units["bluetooth.service"]["Requires"] = ["rpm-ostreed-automatic.service"]
        self.assertIn("would also start rpm-ostreed-automatic.service", self.preview("start", "bluetooth.service").summary)
        f.units["rpm-ostreed-automatic.service"]["ActiveState"] = "active"
        self.assertIs(self.preview("start", "bluetooth.service").status, Status.WARNING)
        # ... and a unit it pulls in stops what that one conflicts with.
        f.units["helper.service"] = unit("helper.service", Conflicts=["sddm.service"])
        f.units["bluetooth.service"]["Requires"] = ["helper.service"]
        self.assertIn("would stop sddm.service", self.preview("start", "bluetooth.service").summary)
        self.assertEqual(f.changes, [])

    def test_a_unit_that_cannot_be_read_is_refused_not_passed(self):  # review of #10
        f = self.fake
        f.units["middle.service"] = unit("middle.service", "active", "running", RequiredBy=["sddm.service"])
        f.units["cups.service"]["RequiredBy"] = ["middle.service"]
        real = f.get_all

        def broken(name, path, interface):
            if path.endswith("middle.service"):
                raise DBusUnavailable("no answer")
            return real(name, path, interface)
        f.get_all = broken
        r = self.preview("stop", "cups.service")
        self.assertIs(r.status, Status.FAILED)
        self.assertIn("could not be read", r.summary)

    def test_endless_chains_are_refused_not_guessed(self):
        f = self.fake
        for i in range(adv.MAX_FOLLOWED + 5):
            f.units[f"c{i}.service"] = unit(f"c{i}.service", "active", "running", RequiredBy=[f"c{i + 1}.service"])
        f.units["cups.service"]["RequiredBy"] = ["c0.service"]
        self.assertIn("too many", self.preview("stop", "cups.service").summary)

    def test_install_tying_to_protected_unit_is_refused(self):
        path = self.fake.units["bluetooth.service"]["FragmentPath"]
        self.fake.files.texts[path] = "[Install]\nRequiredBy=display-manager.service\n"
        r = self.preview("enable", "bluetooth.service")
        self.assertIs(r.status, Status.FAILED)
        self.assertIn("start together with display-manager.service", r.summary)

    def test_debug_shell_and_runtime_settings_are_left_alone(self):
        self.assertTrue(adv.is_protected("debug-shell.service"))
        self.fake.file_state["cups.service"] = "enabled-runtime"
        self.assertIn("only until the next restart", self.preview("disable", "cups.service").summary)

    def test_no_answer_is_reported_as_unknown_with_current_state(self):  # finding 1
        from lcc.backends.systemd_control import ControlNoAnswer

        def silent(action, name):
            raise ControlNoAnswer("no answer")
        self.fake.change = silent
        r = adv._make_run("stop")({"unit": "cups.service"}, self.ctx)
        self.assertIs(r.status, Status.UNKNOWN)
        self.assertIn("may still happen", r.summary)
        self.assertEqual(dict(r.sections[0].pairs)["Now"], "active (running)")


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
