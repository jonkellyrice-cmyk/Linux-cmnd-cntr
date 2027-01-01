"""The Terminal Commands window, off-screen: the form, Run in Terminal and Copy. No terminal is opened."""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover
    HAVE_QT, QT_ERROR = False, str(exc)


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class TerminalCommandsWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, can_run=True):
        from lcc.core import terminal_commands as tc
        from lcc.ui.terminal_commands import TerminalCommandsDialog
        self.ran = []
        with mock.patch.object(tc, "recorded_source_folder", return_value=None):
            self.dialog = TerminalCommandsDialog(run=lambda cid, values: (self.ran.append((cid, values)), "konsole")[1],
                                                 can_run=can_run)
        self.addCleanup(self.dialog.deleteLater)
        return {card.command.id: card for card in self.dialog.cards}

    def test_update_is_one_click(self):
        card = self.make()["update_app"]
        self.assertEqual(card.inputs["folder"].currentText(), "~/Linux-cmnd-cntr")
        self.assertIn("git pull --ff-only", card.preview.text())
        self.assertTrue(card.run_button.isEnabled())
        card.run_button.click()
        self.assertEqual(self.ran, [("update_app", {"folder": "~/Linux-cmnd-cntr"})])
        self.assertIn("konsole", card.problem.text())

    def test_a_typed_value_is_used_and_a_bad_one_stops_run_and_copy(self):
        card = self.make()["update_app"]
        card.inputs["folder"].setEditText("/var/home/me/my repo")
        self.assertEqual(card.preview.text(), "cd '/var/home/me/my repo' && git pull --ff-only && sudo ./packaging/install.sh && ./packaging/build-apps.sh")
        card.inputs["folder"].setEditText("not a folder")
        self.assertFalse(card.run_button.isEnabled())
        self.assertFalse(card.copy_button.isEnabled())
        self.assertIn("Repository folder", card.problem.text())
        card.run_button.click()
        self.assertEqual(self.ran, [])

    def test_copy_puts_the_filled_in_command_on_the_clipboard(self):
        from PySide6.QtGui import QGuiApplication
        card = self.make()["update_app"]
        card.inputs["folder"].setEditText("/srv/lcc")
        card.copy_button.click()
        self.assertEqual(QGuiApplication.clipboard().text(),
                         "cd /srv/lcc && git pull --ff-only && sudo ./packaging/install.sh && ./packaging/build-apps.sh")
        self.assertEqual(card.copy_button.text(), "Copied")

    def test_without_a_terminal_copy_still_works(self):
        card = self.make(can_run=False)["open_app"]
        self.assertFalse(card.run_button.isEnabled())
        self.assertTrue(card.copy_button.isEnabled())

    def test_every_command_has_an_icon(self):
        from lcc.core import terminal_commands as tc
        cards = self.make()
        for c in tc.COMMANDS:
            with self.subTest(c=c.id):
                self.assertTrue(c.icon and all(isinstance(n, str) and n for n in c.icon))
                self.assertIsNotNone(cards[c.id].icon)
        self.assertEqual(len({c.icon[0] for c in tc.COMMANDS}), len(tc.COMMANDS))  # each looks different

    def test_a_command_without_fields_has_no_form(self):
        card = self.make()["open_app"]
        self.assertEqual(card.inputs, {})
        self.assertEqual(card.preview.text(), "linux-command-center")

    def test_the_main_window_opens_it(self):
        from lcc.core.audit import NullAuditLog
        from lcc.core.service import OperationService
        from lcc.operations import build_registry
        from lcc.ui.main_window import MainWindow
        from lcc.ui.terminal_commands import TerminalCommandsDialog
        reg = build_registry()
        win = MainWindow(reg, OperationService(reg, None, NullAuditLog()))
        self.addCleanup(win.deleteLater)
        self.dialog = win.open_terminal_commands()
        self.assertIsInstance(self.dialog, TerminalCommandsDialog)
        self.assertTrue(self.dialog.isVisible())
        self.dialog.close()
        win.close()
