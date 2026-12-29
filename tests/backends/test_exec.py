import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

from lcc.backends import exec as ex


def _trusted(name):
    path = shutil.which(name)
    return path if path and ex.is_trusted_executable(path) else None


class Allowlist(unittest.TestCase):
    def test_unlisted_program_refused(self):
        for name in ("bash", "sh", "rm", "sudo", "doas", "python3", "/usr/bin/lsblk", "/usr/bin/pkexec", "lsblk; id"):
            with self.subTest(name=name), self.assertRaises(ex.ExecRefused):
                ex.Executor().run(name, [])

    def test_no_shell_or_privilege_tools_on_allowlist(self):
        # pkexec is allowed for one use only, the app's updater (tests/security checks that).
        forbidden = {"sh", "bash", "zsh", "dash", "env", "sudo", "su", "doas", "python3",
                     "xdg-terminal-exec", "systemctl", "dd", "rm", "mkfs", "parted", "wipefs"}
        self.assertFalse(forbidden & set(ex.ALLOWED_PROGRAMS))
        self.assertEqual(ex.ALLOWED_PROGRAMS["pkexec"], ("/usr/bin/pkexec",))

    def test_allowlist_paths_are_absolute(self):
        for name, paths in ex.ALLOWED_PROGRAMS.items():
            for p in paths:
                self.assertTrue(os.path.isabs(p), (name, p))

    def test_relative_entry_refused(self):
        with self.assertRaises(ex.ExecRefused):
            ex.resolve("x", {"x": ("bin/x",)})

    def test_user_writable_file_is_not_trusted(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "lsblk")
            with open(fake, "w") as fh:
                fh.write("#!/bin/sh\necho pwned\n")
            os.chmod(fake, 0o777)
            self.assertFalse(ex.is_trusted_executable(fake))
            with self.assertRaises(ex.ProgramUnavailable):
                ex.resolve("lsblk", {"lsblk": (fake,)})

    def test_group_writable_root_file_not_trusted(self):
        st = mock.Mock(st_mode=stat.S_IFREG | 0o775, st_uid=0)
        with mock.patch("os.stat", return_value=st):
            self.assertFalse(ex.is_trusted_executable("/usr/bin/x"))

    def test_root_file_in_a_folder_others_can_write_is_not_trusted(self):  # audit 2026-12-27
        def fake_stat(path):
            if path == "/opt/tools/x":
                return mock.Mock(st_mode=stat.S_IFREG | 0o755, st_uid=0)
            if path == "/opt/tools":
                return mock.Mock(st_mode=stat.S_IFDIR | 0o777, st_uid=0)
            return mock.Mock(st_mode=stat.S_IFDIR | 0o755, st_uid=0)
        with mock.patch("os.stat", side_effect=fake_stat), mock.patch("os.path.realpath", side_effect=lambda p: p), \
                mock.patch("os.access", return_value=True):
            self.assertFalse(ex.is_trusted_executable("/opt/tools/x"))
        with mock.patch("os.stat", side_effect=lambda p: mock.Mock(st_mode=(stat.S_IFREG if p.endswith("x") else
                                                                            stat.S_IFDIR) | 0o755, st_uid=0)), \
                mock.patch("os.path.realpath", side_effect=lambda p: p), mock.patch("os.access", return_value=True):
            self.assertTrue(ex.is_trusted_executable("/opt/tools/x"))

    def test_non_string_and_nul_args_refused(self):
        for args in ([1], [b"x"], ["a\x00b"], [None]):
            with self.subTest(args=args), self.assertRaises(ex.ExecRefused):
                ex.check_args(args)


class Environment(unittest.TestCase):
    def test_env_is_rebuilt(self):
        env = ex.build_env({"LD_PRELOAD": "/tmp/evil.so", "PATH": "/tmp/evil:/usr/bin", "HOME": "/home/u",
                            "PYTHONPATH": "/tmp", "BASH_ENV": "/tmp/x", "IFS": "x"})
        self.assertNotIn("LD_PRELOAD", env)
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("BASH_ENV", env)
        self.assertNotIn("IFS", env)
        self.assertEqual(env["PATH"], "/usr/bin:/bin:/usr/sbin:/sbin")
        self.assertEqual(env["HOME"], "/home/u")


@unittest.skipUnless(_trusted("echo") and _trusted("sleep") and _trusted("head"), "coreutils not trusted here")
class RealRuns(unittest.TestCase):
    def test_arguments_are_not_interpreted_by_a_shell(self):
        execu = ex.Executor({"echo": (_trusted("echo"),)})
        payload = "$(id); `id` && rm -rf / | cat > /tmp/x"
        res = execu.run("echo", [payload])
        self.assertTrue(res.ok)
        self.assertEqual(res.stdout.strip(), payload)

    def test_timeout_kills(self):
        execu = ex.Executor({"sleep": (_trusted("sleep"),)})
        res = execu.run("sleep", ["10"], timeout=0.5)
        self.assertTrue(res.timed_out)
        self.assertFalse(res.ok)

    def test_output_cap(self):
        execu = ex.Executor({"head": (_trusted("head"),)}, max_output=1000)
        res = execu.run("head", ["-c", "100000", "/dev/zero"])
        self.assertTrue(res.truncated)
        self.assertLessEqual(len(res.stdout), 1000)


if __name__ == "__main__":
    unittest.main()
