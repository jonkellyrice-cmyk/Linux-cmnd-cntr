"""Phase 4 in the real window, off-screen: the Advanced Mode banner, the 'off' notes, and the
extra 'I understand' step for high-risk changes, by mouse and by gamepad. Fake operations only."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover
    HAVE_QT, QT_ERROR = False, str(exc)

from tests.ui.test_confirm_ui import _spin_until


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class AdvancedWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, ceiling):
        from lcc.core.audit import NullAuditLog
        from lcc.core.model import Effect, Result, RiskLevel, Status
        from lcc.core.registry import Category, Operation, Registry, Reversibility
        from lcc.core.service import OperationService
        from lcc.ui.main_window import MainWindow

        self.ran = []
        reg = Registry()
        reg.register(Operation("demo.high", "Demo Stop", Category.ADVANCED, "Stops a demo service.",
                               RiskLevel.HIGH, (Effect.CHANGES_SERVICES,),
                               lambda p, c: (self.ran.append("high"), Result(Status.OK, "Stopped."))[1],
                               reversible=Reversibility.UNDO, preview=lambda p, c: Result(Status.WARNING, "Would stop."),
                               fingerprint=lambda p, c: "same", undo_hint="Start it again."))
        reg.register(Operation("demo.moderate", "Demo Update", Category.MAINTENANCE, "Updates a demo thing.",
                               RiskLevel.MODERATE, (Effect.CHANGES_APPS,), lambda p, c: Result(Status.OK, "ok"),
                               reversible=Reversibility.UNDO, preview=lambda p, c: Result(Status.OK, "Would update."),
                               fingerprint=lambda p, c: "same", undo_hint="u"))
        self.win = MainWindow(reg, OperationService(reg, None, NullAuditLog(), max_risk=ceiling))
        self.win.show()
        self.win.activateWindow()
        return self.win

    def tearDown(self):
        if self.win.confirm_dialog is not None:
            self.win.confirm_dialog.reject()
        self.win.close()
        self.win.deleteLater()
        _spin_until(lambda: False, 50)

    def dialog(self):
        self.assertTrue(_spin_until(lambda: self.win.confirm_dialog is not None and self.win.confirm_dialog.isVisible()))
        return self.win.confirm_dialog

    def idle(self):
        self.assertTrue(_spin_until(lambda: not self.win.running and self.win.confirm_dialog is None))

    def test_maintenance_session_keeps_high_off(self):
        from lcc.core.model import RiskLevel
        win = self.make(RiskLevel.MODERATE)
        self.assertFalse(win.advanced_banner.isVisible())
        self.assertFalse(win.cards["demo.high"].button.isEnabled())
        self.assertIn("Mode button", win.cards["demo.high"].allowed_note.text())
        self.assertTrue(win.cards["demo.moderate"].button.isEnabled())

    def test_advanced_session_shows_banner_and_needs_understanding(self):
        from lcc.core.model import RiskLevel
        win = self.make(RiskLevel.HIGH)
        self.assertTrue(win.advanced_banner.isVisible())
        win.run_operation("demo.high")
        d = self.dialog()
        self.assertFalse(d.confirm_button.isEnabled())
        d.understand.setChecked(True)
        self.assertTrue(d.confirm_button.isEnabled())
        d.confirm_button.click()
        self.idle()
        self.assertEqual(self.ran, ["high"])

    def test_moderate_dialog_has_no_extra_step(self):
        from lcc.core.model import RiskLevel
        self.make(RiskLevel.HIGH).run_operation("demo.moderate")
        d = self.dialog()
        self.assertIsNone(d.understand)
        self.assertTrue(d.confirm_button.isEnabled())

    def test_gamepad_must_tick_before_confirming(self):
        from lcc.core.model import RiskLevel
        win = self.make(RiskLevel.HIGH)
        nav = win.gamepad
        win.run_operation("demo.high")
        d = self.dialog()
        nav.dispatch("right")  # Confirm is off, so the next stop is the box
        self.assertIs(QApplication.focusWidget(), d.understand)
        nav.dispatch("right")
        self.assertIs(QApplication.focusWidget(), d.understand)  # still nothing further to reach
        nav.dispatch("confirm")  # ticks the box
        self.assertTrue(d.understand.isChecked())
        self.assertEqual(self.ran, [])
        nav.dispatch("right")
        self.assertIs(QApplication.focusWidget(), d.confirm_button)
        nav.dispatch("confirm")
        self.idle()
        self.assertEqual(self.ran, ["high"])


if __name__ == "__main__":
    unittest.main()
