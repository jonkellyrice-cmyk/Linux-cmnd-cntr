"""The My Apps window, off-screen."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover
    HAVE_QT, QT_ERROR = False, str(exc)


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class MyAppsWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, installed=frozenset(), can_build=True):
        from lcc.ui.my_apps import MyAppsDialog
        self.launched, self.builds, self.updates = [], [], []
        self.dialog = MyAppsDialog(installed=lambda: installed, launch=self.launched.append,
                                   build=lambda: (self.builds.append(1), "konsole")[1],
                                   update=lambda: (self.updates.append(1), "konsole")[1], can_build=can_build)
        return self.dialog

    def tearDown(self):
        self.dialog.deleteLater()

    def test_every_app_has_a_card(self):
        from lcc.core import my_apps
        d = self.make()
        self.assertEqual(set(d.cards), {a.id for a in my_apps.APPS})

    def test_open_is_only_for_installed_apps(self):
        d = self.make(installed=set())
        card = d.cards["local.lcc.DeskClock"]
        self.assertFalse(card.open_button.isEnabled())
        self.assertIn("Not built yet", card.status.text())
        d._installed = lambda: {"local.lcc.DeskClock"}
        d.refresh_button.click()
        self.assertTrue(card.open_button.isEnabled())
        card.open_button.click()
        self.assertEqual(self.launched, ["local.lcc.DeskClock"])

    def test_unknown_install_state_is_said_plainly(self):
        d = self.make(installed=None)
        card = d.cards["local.lcc.DeskClock"]
        self.assertFalse(card.open_button.isEnabled())
        self.assertIn("Could not ask Flatpak", card.status.text())

    def test_build_opens_the_terminal_command(self):
        d = self.make()
        d.build_button.click()
        self.assertEqual(self.builds, [1])
        self.assertIn("konsole", d.message.text())

    def test_build_needs_a_terminal(self):
        d = self.make(can_build=False)
        self.assertFalse(d.build_button.isEnabled())
        self.assertFalse(d.update_button.isEnabled())

    def test_update_runs_the_update_and_refresh_does_not(self):
        d = self.make()
        d.refresh_button.click()
        self.assertEqual((self.updates, self.builds), ([], []))  # Refresh only checks
        d.update_button.click()
        self.assertEqual((self.updates, self.builds), ([1], []))
        self.assertIn("Updating in konsole", d.message.text())

    def test_the_update_button_runs_the_update_command(self):
        from unittest import mock
        from lcc.core import terminal_commands as tc
        from lcc.ui import my_apps as ui
        with mock.patch.object(tc, "folder_choices", return_value=["~/Linux-cmnd-cntr"]), \
                mock.patch.object(tc, "run_in_terminal", return_value="konsole") as run:
            ui.update_in_terminal()
        run.assert_called_once_with("update_app", {"folder": "~/Linux-cmnd-cntr"})
        self.make()  # for tearDown
        self.assertTrue(tc.render(tc.get("update_app"), {"folder": "~/Linux-cmnd-cntr"})
                        .endswith("./packaging/build-apps.sh"))

    def test_the_build_button_runs_the_build_apps_command(self):
        from unittest import mock
        from lcc.core import terminal_commands as tc
        from lcc.ui import my_apps as ui
        with mock.patch.object(tc, "folder_choices", return_value=["~/Linux-cmnd-cntr"]), \
                mock.patch.object(tc, "run_in_terminal", return_value="konsole") as run:
            ui.build_in_terminal()
        run.assert_called_once_with("build_apps", {"folder": "~/Linux-cmnd-cntr"})
        self.make()  # for tearDown
        self.assertEqual(tc.render(tc.get("build_apps"), {"folder": "~/Linux-cmnd-cntr"}),
                         "cd ~/Linux-cmnd-cntr && ./packaging/build-apps.sh")

    def test_the_main_window_opens_it(self):
        from lcc.core.audit import NullAuditLog
        from lcc.core.service import OperationService
        from lcc.operations import build_registry
        from lcc.ui import my_apps as ui
        from lcc.ui.main_window import MainWindow
        from unittest import mock
        reg = build_registry()
        win = MainWindow(reg, OperationService(reg, None, NullAuditLog()))
        with mock.patch.object(ui.my_apps, "installed_ids", return_value=set()):
            self.dialog = win.open_my_apps()
        self.assertEqual(self.dialog.windowTitle(), "My Apps")
        self.dialog.close()
        win.close()
        win.deleteLater()
