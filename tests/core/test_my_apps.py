"""My Apps: the catalog matches apps/, each app's sandbox stays small, and only our apps can be started."""
import re
import unittest
from pathlib import Path
from unittest import mock

from lcc.backends import exec as ex
from lcc.backends.exec import ExecResult
from lcc.core import my_apps

ROOT = Path(__file__).resolve().parents[2]
APPS_DIR = ROOT / "apps"
# Everything a home-made app's sandbox may ask for: a window, the GPU and sound. No network, no files.
ALLOWED_FINISH_ARGS = {"--share=ipc", "--socket=wayland", "--socket=fallback-x11", "--device=dri",
                       "--socket=pulseaudio"}


def finish_args(manifest: Path) -> set[str]:
    args, inside = set(), False
    for line in manifest.read_text().splitlines():
        if re.match(r"^finish-args:\s*$", line):
            inside = True
            continue
        if inside:
            m = re.match(r"^\s+-\s+(\S+)", line)
            if m:
                args.add(m.group(1))
            elif line.strip() and not line.startswith(" "):
                inside = False
    return args


def result(stdout="", code=0):
    return ExecResult(argv=("flatpak",), returncode=code, stdout=stdout, stderr="", timed_out=False, truncated=False)


class Catalog(unittest.TestCase):
    def test_every_app_folder_is_listed_and_every_listed_app_has_its_files(self):
        manifests = {m.stem: m.parent.name for m in APPS_DIR.glob("*/*.yml") if m.parent.name != "common"}
        self.assertEqual(manifests, {a.id: a.folder for a in my_apps.APPS})
        for app in my_apps.APPS:
            with self.subTest(app=app.id):
                folder = APPS_DIR / app.folder
                self.assertTrue(ex.HOME_APP_ID.fullmatch(app.id))
                self.assertIn(f"id: {app.id}\n", (folder / f"{app.id}.yml").read_text())
                self.assertTrue((folder / f"{app.id}.desktop").is_file())
                self.assertTrue((folder / f"{app.id}.svg").is_file())
                self.assertTrue(app.icon and app.name and app.description)

    def test_each_sandbox_gets_only_a_window_the_gpu_and_sound(self):
        for app in my_apps.APPS:
            with self.subTest(app=app.id):
                args = finish_args(APPS_DIR / app.folder / f"{app.id}.yml")
                self.assertTrue(args, "no finish-args found")
                self.assertLessEqual(args, ALLOWED_FINISH_ARGS)

    def test_window_rules_match_their_app(self):
        for rule in APPS_DIR.glob("*/kwin-rule.ini"):
            with self.subTest(rule=str(rule)):
                app = next(a for a in my_apps.APPS if a.folder == rule.parent.name)
                self.assertIn(f"wmclass={app.id}\n", rule.read_text())

    def test_the_clock_sets_its_app_id_for_the_window_rule(self):
        self.assertIn('setDesktopFileName(QStringLiteral("local.lcc.DeskClock"))',
                      (APPS_DIR / "desk-clock/src/main.cpp").read_text())

    def test_the_build_script_is_not_run_as_root(self):
        script = (ROOT / "packaging/build-apps.sh").read_text()
        self.assertIn('[ "$(id -u)" -ne 0 ] || fail', script)
        self.assertNotIn("sudo ", script.split("set -uo pipefail", 1)[1])


class Installed(unittest.TestCase):
    def test_only_our_apps_are_reported(self):
        run = mock.Mock(return_value=result("local.lcc.DeskClock\norg.mozilla.firefox\n"))
        self.assertEqual(my_apps.installed_ids(run), {"local.lcc.DeskClock"})
        run.assert_called_once_with("flatpak", my_apps.LIST_ARGS, timeout=20)

    def test_unknown_when_flatpak_fails(self):
        self.assertIsNone(my_apps.installed_ids(mock.Mock(return_value=result(code=1))))
        self.assertIsNone(my_apps.installed_ids(mock.Mock(side_effect=ex.ProgramUnavailable("flatpak"))))


class Launching(unittest.TestCase):
    def test_launch_starts_only_listed_apps(self):
        started = []
        my_apps.launch("local.lcc.DeskClock", started.append)
        self.assertEqual(started, ["local.lcc.DeskClock"])
        with self.assertRaises(KeyError):
            my_apps.launch("org.kde.konsole", started.append)
        self.assertEqual(started, ["local.lcc.DeskClock"])

    def test_the_argv_is_fixed_and_the_id_is_checked(self):
        with mock.patch.object(ex, "resolve", return_value="/usr/bin/flatpak"):
            self.assertEqual(ex.home_app_argv("local.lcc.DeskClock"), ["/usr/bin/flatpak", "run", "local.lcc.DeskClock"])
            for bad in ("org.kde.konsole", "local.lcc.Desk Clock", "local.lcc.x;rm -rf ~", "--command=sh",
                        "local.lcc.", "local.lcc.DeskClock\n", 5):
                with self.subTest(bad=bad), self.assertRaises(ex.ExecRefused):
                    ex.home_app_argv(bad)

    def test_launch_is_detached_with_the_session_environment(self):
        with mock.patch.object(ex, "resolve", return_value="/usr/bin/flatpak"), \
                mock.patch.object(ex.subprocess, "Popen") as popen:
            ex.launch_home_app("local.lcc.DeskClock")
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["/usr/bin/flatpak", "run", "local.lcc.DeskClock"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertFalse(kwargs["shell"])
        self.assertEqual(kwargs["env"], ex.terminal_env())
