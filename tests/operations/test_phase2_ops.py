"""The Phase 2 list-based operations: argument building, list parsing, output parsing."""
import unittest
from pathlib import Path

from lcc.backends.exec import ExecResult
from lcc.core.model import KeyValue, Status, Table
from lcc.core.params import ParamError
from lcc.operations import software, system

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

FLATPAK_INFO = """Firefox - Fast, Private & Safe Web Browser

          ID: org.mozilla.firefox
         Ref: app/org.mozilla.firefox/x86_64/stable
     Version: 128.0
     License: MPL-2.0
Installation: system
   Installed: 254.6 MB
"""


class FakeExecutor:
    def __init__(self, stdout="", returncode=0):
        self.stdout, self.returncode, self.calls = stdout, returncode, []

    def run(self, name, args, timeout=15):
        self.calls.append((name, tuple(args)))
        return ExecResult((f"/usr/bin/{name}", *args), self.returncode, self.stdout, "")


class Ctx:
    def __init__(self, executor):
        self.executor = executor


class ServiceLogs(unittest.TestCase):
    def test_unit_stays_attached_to_its_option(self):
        args = system.service_log_args("sshd.service")
        self.assertEqual(args[0], "--unit=sshd.service")
        self.assertNotIn("sshd.service", args[1:])

    def test_parameter_rejects_option_like_and_odd_values(self):
        for bad in ("-x.service", "--help", "a b.service", "../x.service", "sshd", "x.service;reboot"):
            with self.subTest(value=bad), self.assertRaises(ParamError):
                system.SERVICE_PARAMS.validate({"unit": bad})
        self.assertEqual(system.SERVICE_PARAMS.validate({"unit": "getty@tty1.service"}),
                         {"unit": "getty@tty1.service"})

    def test_choices_keep_services_only(self):
        units = [("sshd.service", "OpenSSH", "loaded", "active", "running"),
                 ("tmp.mount", "Temp", "loaded", "active", "mounted"),
                 ("-bad.service", "", "loaded", "active", "running"),
                 ("cups.service", "", "loaded", "inactive", "dead")]
        self.assertEqual(system.build_service_choices(units),
                         [("cups.service", "cups.service"), ("sshd.service", "sshd.service — OpenSSH")])

    def test_journal_parsing(self):
        r = system.parse_service_journal("bluetooth.service", (FIXTURES / "journal.jsonl").read_text())
        table = r.sections[0]
        self.assertIsInstance(table, Table)
        self.assertEqual(len(table.rows), 3)
        self.assertEqual(table.columns, ("Time", "Severity", "Message"))
        self.assertIs(r.status, Status.WARNING)  # one entry is an error
        self.assertIn("bluetooth.service", r.summary)

    def test_empty_journal(self):
        r = system.parse_service_journal("x.service", "")
        self.assertIs(r.status, Status.OK)
        self.assertIn("nothing", r.summary)

    def test_runner_uses_allowlisted_journalctl(self):
        ex = FakeExecutor("")
        r = system.run_service_logs({"unit": "x.service"}, Ctx(ex))
        self.assertEqual(ex.calls, [("journalctl", system.service_log_args("x.service"))])
        self.assertIs(r.status, Status.OK)


class AppDetails(unittest.TestCase):
    def test_app_id_after_end_of_options(self):
        self.assertEqual(software.app_info_args("org.mozilla.firefox"), ("info", "--", "org.mozilla.firefox"))

    def test_parameter_rejects_option_like_values(self):
        for bad in ("--help", "-org.x.y", "org", "org.x y.z", "org/x/y"):
            with self.subTest(value=bad), self.assertRaises(ParamError):
                software.APP_PARAMS.validate({"app": bad})

    def test_parse_info(self):
        r = software.parse_flatpak_info("org.mozilla.firefox", FLATPAK_INFO)
        self.assertEqual(r.summary, "Firefox - Fast, Private & Safe Web Browser")
        kv = r.sections[0]
        self.assertIsInstance(kv, KeyValue)
        self.assertIn(("Version", "128.0"), kv.pairs)
        self.assertIn(("Installed", "254.6 MB"), kv.pairs)

    def test_parse_info_without_details_is_an_error(self):
        with self.assertRaises(ValueError):
            software.parse_flatpak_info("org.x.y", "error: org.x.y not installed\n")

    def test_choices_from_flatpak_list(self):
        ex = FakeExecutor((FIXTURES / "flatpak_list.tsv").read_text())
        choices = software.app_choices(Ctx(ex))["app"]
        self.assertTrue(choices)
        self.assertTrue(all(software.APP_PARAMS.validate({"app": v}) for v, _ in choices))
        self.assertEqual(ex.calls, [("flatpak", software.FLATPAK_LIST_ARGS)])

    def test_choices_failure_raises_for_the_service_to_report(self):
        with self.assertRaises(RuntimeError):
            software.app_choices(Ctx(FakeExecutor("", returncode=1)))


if __name__ == "__main__":
    unittest.main()
