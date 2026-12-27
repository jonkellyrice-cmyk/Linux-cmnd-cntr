import unittest

from lcc.selftest.report import FAILED, NOT_HERE, UNKNOWN, WARN, WORKS, Check, Report, redact, render


class Redaction(unittest.TestCase):
    SECRETS = {"/home/alice": "~", "alice": "[user]", "alices-pc": "[computer name]"}

    def test_drive_world_wide_names(self):  # audit 2026-12-27
        self.assertEqual(redact("wwn 0x5002538e40a1b2c3, naa.5000c500a1b2c3d4", {}), "wwn [id], [id]")

    def test_personal_values(self):
        text = redact("Log in /home/alice/x by alice on ALICES-PC", self.SECRETS)
        self.assertEqual(text, "Log in ~/x by [user] on [computer name]")

    def test_addresses(self):
        text = redact("mac 3c:22:fb:01:02:03 ip 192.168.1.20 v6 fe80::1c2:3ff:fe4a:1 and 2001:db8:0:0:1:2:3:4", {})
        self.assertNotIn("3c:22", text)
        self.assertNotIn("192.168", text)
        self.assertNotIn("fe80", text)
        self.assertNotIn("2001:db8", text)

    def test_leaves_loopback_times_and_versions(self):
        text = "127.0.0.1 ::1 at 16:28:07 version 6.12.1 took 1.5 s"
        self.assertEqual(redact(text, {}), text)

    def test_values_are_whole_words_and_one_letter_is_kept(self):
        self.assertEqual(redact("pc is up", {"pc": "[computer name]"}), "[computer name] is up")
        self.assertEqual(redact("Sleep lee", {"lee": "[user]"}), "Sleep [user]")
        self.assertEqual(redact("a b", {"a": "[user]"}), "a b")

    def test_disk_and_machine_identifiers(self):
        text = redact('serial: S3X9 "serial":"Q1" 0123456789abcdef0123456789abcdef '
                      '3f2504e0-4f89-11d3-9a0c-0305e82c3301 /run/media/al/Backup 12:30:45', {})
        self.assertEqual(text, 'serial: [serial] "serial":"[serial]" [id] [id] /run/media/[user]/[drive] 12:30:45')


class Rendering(unittest.TestCase):
    def report(self, *checks, stopped=False):
        return Report(started="2026-12-18 10:00", facts=[("System", "Bazzite 41")], checks=list(checks),
                      total_seconds=12.0, stopped_early=stopped)

    def test_all_good(self):
        text = render(self.report(Check("A", "One", WORKS, "fine", 0.2), Check("A", "Two", NOT_HERE, "absent")))
        self.assertIn("Everything that could be checked on this computer works", text)
        self.assertIn("| One | ✅ Works | 0.2 s | fine |", text)
        self.assertNotIn("Problems, and why", text)
        self.assertIn("What the self-test does not check", text)

    def test_problems_have_reasons_and_details(self):
        detail = "\n".join(f"line {i}" for i in range(30))
        text = render(self.report(Check("A", "Bad", FAILED, "it broke", 1.0, detail),
                                  Check("B", "Odd", UNKNOWN, "unclear"), Check("B", "Meh", WARN, "warned")))
        self.assertIn("**2 problem(s) found.**", text)
        self.assertIn("### Bad (A)", text)
        self.assertIn("line 14", text)
        self.assertNotIn("line 15", text)
        self.assertIn("15 more line(s)", text)
        self.assertNotIn("### Meh", text)  # a warning is not a problem

    def test_stopped_early_says_so(self):
        self.assertIn("Stopped before the end", render(self.report(stopped=True)))

    def test_table_cells_cannot_break_the_table(self):
        text = render(self.report(Check("A", "x|y", WORKS, "a\nb|c")))
        self.assertIn("| x\\|y | ✅ Works | 0.0 s | a b\\|c |", text)

    def test_report_is_redacted(self):
        text = render(self.report(Check("A", "Net", WORKS, "address 10.0.0.5 on box1")), {"box1": "[computer name]"})
        self.assertNotIn("10.0.0.5", text)
        self.assertNotIn("box1", text)


if __name__ == "__main__":
    unittest.main()
