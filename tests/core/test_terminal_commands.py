"""Terminal Commands: filling in fields safely, and the terminal window's script."""
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from lcc.backends import exec as ex
from lcc.core import terminal_commands as tc


def no_record():
    return mock.patch.object(tc, "recorded_source_folder", return_value=None)


class Rendering(unittest.TestCase):
    def test_every_command_renders_with_its_first_choices(self):
        self.assertEqual(len({c.id for c in tc.COMMANDS}), len(tc.COMMANDS))
        with no_record():
            for c in tc.COMMANDS:
                with self.subTest(c=c.id):
                    values = {f.name: f.options()[0] for f in c.fields}
                    self.assertTrue(tc.render(c, values))

    def test_every_command_is_valid_bash(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash not installed")
        with no_record():
            for c in tc.COMMANDS:
                with self.subTest(c=c.id):
                    line = tc.render(c, {f.name: f.options()[0] for f in c.fields})
                    done = subprocess.run([bash, "-n", "-c", line], capture_output=True, text=True)
                    self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_restart_into_setup_asks_before_restarting(self):
        line = tc.render(tc.get("restart_to_bios"), {})
        self.assertTrue(line.startswith("read -r -p "))
        self.assertIn("&& systemctl reboot --firmware-setup", line)

    def test_update_is_one_click_with_the_default_folder(self):
        with no_record():
            self.assertEqual(tc.folder_choices(), ["~/Linux-cmnd-cntr"])
        self.assertEqual(tc.render(tc.get("update_app"), {"folder": "~/Linux-cmnd-cntr"}),
                         "cd ~/Linux-cmnd-cntr && git pull --ff-only && sudo ./packaging/install.sh && ./packaging/build-apps.sh")

    def test_a_value_is_always_one_word_never_a_second_command(self):
        update = tc.get("update_app")
        for value in ("/home/me/my folder", "/x; rm -rf ~", "/x && reboot", "/$(id)", "/`id`", "/a'b\"c",
                      "~/odd; name", "/x | tee y", "/x\\"):
            with self.subTest(value=value):
                words = shlex.split(tc.render(update, {"folder": value}))
                self.assertEqual(words, ["cd", value, "&&", "git", "pull", "--ff-only", "&&", "sudo",
                                         "./packaging/install.sh", "&&", "./packaging/build-apps.sh"])

    def test_tilde_stays_expandable(self):
        self.assertEqual(tc.shell_word("~/my folder"), "~/'my folder'")
        self.assertEqual(tc.shell_word("~/Linux-cmnd-cntr"), "~/Linux-cmnd-cntr")

    def test_bad_values_are_refused(self):
        update = tc.get("update_app")
        for value in ("", "   ", "relative/folder", "~user/x", "/a\nb", "/a\x00b", "/a\x1bb"):
            with self.subTest(value=value), self.assertRaises(tc.CommandError):
                tc.render(update, {"folder": value})
        with self.assertRaises(tc.CommandError):
            tc.render(tc.get("open_app"), {"extra": "x"})
        with self.assertRaises(tc.CommandError):
            tc.get("rm -rf /")

    def test_recorded_folder(self):
        with tempfile.TemporaryDirectory() as d:
            path = f"{d}/source-folder"
            for text, want in (("/var/home/me/Linux-cmnd-cntr\n", "/var/home/me/Linux-cmnd-cntr"),
                               ("relative\n", None), ("/a\n/b\n", None), ("", None), ("~/x\n", None)):
                with open(path, "w") as f:
                    f.write(text)
                self.assertEqual(tc.recorded_source_folder(path), want, text)
            self.assertIsNone(tc.recorded_source_folder(f"{d}/missing"))

    def test_run_in_terminal_opens_only_the_filled_in_command(self):
        opened = []
        tc.run_in_terminal("update_app", {"folder": "/srv/x y"}, opener=lambda c: (opened.append(c), "konsole")[1])
        self.assertEqual(opened, ["cd '/srv/x y' && git pull --ff-only && sudo ./packaging/install.sh && ./packaging/build-apps.sh"])
        with self.assertRaises(tc.CommandError):
            tc.run_in_terminal("update_app", {"folder": "nope"}, opener=lambda c: self.fail("opened"))


class TerminalWindow(unittest.TestCase):
    def test_argv_shape(self):
        argv = ex.terminal_argv("echo hi", ("konsole", "/usr/bin/konsole", ("-e",)), "/usr/bin/bash")
        self.assertEqual(argv[:4], ["/usr/bin/konsole", "-e", "/usr/bin/bash", "-c"])
        self.assertEqual(len(argv), 5)
        argv = ex.terminal_argv("echo hi", ("ptyxis", "/usr/bin/ptyxis", ("--new-window", "--")), "/bin/bash")
        self.assertEqual(argv[:5], ["/usr/bin/ptyxis", "--new-window", "--", "/bin/bash", "-c"])

    def test_no_terminal(self):
        with mock.patch.object(ex, "find_terminal", return_value=None), self.assertRaises(ex.NoTerminal):
            ex.terminal_argv("echo hi")

    def test_only_the_two_known_terminals(self):
        self.assertEqual(set(ex.TERMINALS), {"konsole", "ptyxis"})
        for paths, _before in ex.TERMINALS.values():
            self.assertTrue(all(p.startswith("/usr/bin/") for p in paths))

    def test_environment(self):
        env = ex.terminal_env({"WAYLAND_DISPLAY": "wayland-0", "LD_PRELOAD": "/evil.so", "HOME": "/h",
                               "PYTHONPATH": "/x"})
        self.assertEqual(env["WAYLAND_DISPLAY"], "wayland-0")
        self.assertTrue(env["PATH"].startswith("/usr/local/bin:"))
        self.assertNotIn("LD_PRELOAD", env)
        self.assertNotIn("PYTHONPATH", env)

    @unittest.skipUnless(shutil.which("bash"), "bash is not installed")
    def test_the_window_shows_then_runs_the_command_and_says_how_it_ended(self):
        for command, ending in (("echo hi; echo 'quoted; text'", "Finished."), ("false", "exit code 1")):
            with self.subTest(command=command):
                out = subprocess.run([shutil.which("bash"), "-c", ex.terminal_script(command)],
                                     stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10).stdout
                self.assertTrue(out.startswith(f"Running: {command}\n"), out)
                self.assertIn(ending, out)
        out = subprocess.run([shutil.which("bash"), "-c", ex.terminal_script("echo hi")],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10).stdout
        self.assertIn("\nhi\n", out)
