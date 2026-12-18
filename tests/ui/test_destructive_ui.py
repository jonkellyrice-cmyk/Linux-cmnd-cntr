"""Phase 5 in the real window, off-screen: a destructive operation needs its phrase typed
exactly, and the gamepad alone can only cancel. A fake operation, approved only inside the test."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover
    HAVE_QT, QT_ERROR = False, str(exc)

from tests.ui.test_confirm_ui import _spin_until


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class DestructiveWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from lcc.core import service as service_mod
        from lcc.core.audit import NullAuditLog
        from lcc.core.model import Effect, Result, RiskLevel, Status
        from lcc.core.registry import Category, Operation, Registry, Reversibility
        from lcc.core.service import OperationService
        from lcc.ui.main_window import MainWindow

        patch = mock.patch.object(service_mod, "DESTRUCTIVE_APPROVED", frozenset({"demo.wipe"}))
        patch.start()
        self.addCleanup(patch.stop)
        self.ran, self.asked = [], []
        reg = Registry()
        reg.register(Operation("demo.wipe", "Demo Wipe", Category.ADVANCED, "Erases a demo device.",
                               RiskLevel.DESTRUCTIVE, (Effect.ERASES_DATA,),
                               lambda p, c: (self.ran.append(1), Result(Status.OK, "Wiped."))[1],
                               reversible=Reversibility.NONE,
                               preview=lambda p, c: Result(Status.WARNING, "Would erase <b>loop7</b>."),
                               fingerprint=lambda p, c: "same", undo_hint="None.",
                               confirm_phrase=lambda p, c: "erase <loop7>"))
        gate = SimpleNamespace(authorize=lambda title: (self.asked.append(title), (True, "authorized"))[1])
        self.win = MainWindow(reg, OperationService(reg, SimpleNamespace(fresh_auth=gate), NullAuditLog(),
                                                    max_risk=RiskLevel.DESTRUCTIVE))
        self.win.show()
        self.win.activateWindow()

    def tearDown(self):
        if self.win.confirm_dialog is not None:
            self.win.confirm_dialog.reject()
        self.win.close()
        self.win.deleteLater()
        _spin_until(lambda: False, 50)

    def dialog(self):
        self.win.run_operation("demo.wipe")
        self.assertTrue(_spin_until(lambda: self.win.confirm_dialog is not None and self.win.confirm_dialog.isVisible()))
        return self.win.confirm_dialog

    def test_confirm_needs_box_and_exact_text(self):
        d = self.dialog()
        self.assertIn("erase <loop7>", d.typed_label.text())  # shown as plain text, not markup
        self.assertFalse(d.confirm_button.isEnabled())
        d.understand.setChecked(True)
        self.assertFalse(d.confirm_button.isEnabled())
        for wrong in ("erase loop7", "Erase <loop7>", "erase <loop7> "):
            d.typed.setText(wrong)
            self.assertFalse(d.confirm_button.isEnabled(), wrong)
        d.typed.setText("erase <loop7>")
        self.assertTrue(d.confirm_button.isEnabled())
        d.understand.setChecked(False)
        self.assertFalse(d.confirm_button.isEnabled())
        d.understand.setChecked(True)
        d.confirm_button.click()
        self.assertTrue(_spin_until(lambda: self.ran == [1]))
        self.assertEqual(self.asked, ["Demo Wipe"])

    def test_gamepad_alone_cannot_confirm(self):
        d = self.dialog()
        nav = self.win.gamepad
        nav.dispatch("right")
        nav.dispatch("confirm")  # ticks the box
        for _ in range(4):
            nav.dispatch("right")
            nav.dispatch("confirm")
        self.assertFalse(d.confirm_button.isEnabled())
        self.assertNotIn(d.typed, d.buttons())
        nav.dispatch("back")
        self.assertTrue(_spin_until(lambda: self.win.confirm_dialog is None))
        self.assertEqual(self.ran, [])
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
