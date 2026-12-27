"""Phase 7: the Self-Test button is easy to find, starts on its own, and ends with a report to copy."""
import os
import tempfile
import threading
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover
    HAVE_QT, QT_ERROR = False, str(exc)


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class SelfTestButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from lcc.core.audit import NullAuditLog
        from lcc.core.model import Effect, Result, RiskLevel, Status
        from lcc.core.registry import Category, Operation, Registry, Reversibility
        from lcc.core.service import OperationService
        from lcc.ui.main_window import MainWindow
        from tests.selftest.test_runner import Context

        self.state = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict("os.environ", {"XDG_STATE_HOME": self.state.name})
        self.env.start()
        self.ran = []
        self.gate = threading.Event()
        self.gate.set()
        reg = Registry()
        reg.register(Operation("demo.slow", "Demo Slow", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                               (Effect.READS_SYSTEM_STATE,),
                               lambda p, c: self.gate.wait(5) and Result(Status.OK, "slow but fine")))
        reg.register(Operation("demo.read", "Demo Read", Category.SYSTEM, "s", RiskLevel.READ_ONLY,
                               (Effect.READS_SYSTEM_STATE,), lambda p, c: Result(Status.OK, "fine")))
        reg.register(Operation("demo.write", "Demo Write", Category.SYSTEM, "s", RiskLevel.MODERATE,
                               (Effect.CHANGES_SERVICES,), lambda p, c: self.ran.append(1) or Result(Status.OK, "x"),
                               reversible=Reversibility.NONE, preview=lambda p, c: Result(Status.OK, "would"),
                               fingerprint=lambda p, c: "same"))
        self.service = OperationService(reg, Context(), NullAuditLog(), max_risk=RiskLevel.MODERATE)
        self.win = MainWindow(reg, self.service)
        self.win.show()

    def tearDown(self):
        if self.win.self_test_dialog is not None:
            self.win.self_test_dialog.close()
        self.win.close()
        self.env.stop()
        self.state.cleanup()

    def _wait_done(self, dialog, timeout_ms=10000):
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(20)
        timer.timeout.connect(lambda: dialog.is_finished and loop.quit())
        timer.start()
        QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec()
        QCoreApplication.processEvents()

    def test_button_sits_by_the_search_box(self):
        button = self.win.self_test_button
        self.assertTrue(button.isVisible())
        self.assertEqual(button.text(), "Self-Test")
        self.assertIs(button.parentWidget(), self.win.search.parentWidget())

    def test_one_press_runs_everything_and_offers_the_copy(self):
        self.win.self_test_button.click()
        dialog = self.win.self_test_dialog
        self.assertIsNotNone(dialog)
        self.assertFalse(dialog.copy_button.isEnabled())
        self._wait_done(dialog)
        self.assertTrue(dialog.is_finished)
        self.assertEqual(self.ran, [])  # nothing changed, even in a session that allows changes
        text = dialog.report.toPlainText()
        self.assertIn("# Linux Command Center: self-test report", text)
        self.assertIn("Demo Read", text)
        self.assertTrue(dialog.copy_button.isEnabled())
        self.assertIn("Saved to", dialog.saved.text())
        dialog.copy_button.click()
        self.assertEqual(QGuiApplication.clipboard().text(), dialog.report_text)
        self.assertEqual(dialog.copy_button.text(), "Copied ✓")

    def test_shortcut_opens_a_single_dialog(self):
        self.win.open_self_test()
        first = self.win.self_test_dialog
        self.win.open_self_test()
        self.assertIs(self.win.self_test_dialog, first)
        self._wait_done(first)


    def test_closing_while_running_stops_and_reopening_shows_that_run(self):
        self.gate.clear()
        self.win.open_self_test()
        first = self.win.self_test_dialog
        first.reject()  # the person closes it while a check is still going
        self.assertFalse(first.is_finished)
        self.win.open_self_test()
        self.assertIs(self.win.self_test_dialog, first)  # no second run at the same time
        self.assertTrue(first.isVisible())
        self.gate.set()
        self._wait_done(first)
        self.assertIn("Not saved", first.saved.text())
        self.assertIn("stopped", first.report.toPlainText().lower())
        first.close()
        self.win.open_self_test()  # once it has ended and been closed, a new press starts a new run
        self.assertIsNot(self.win.self_test_dialog, first)
        self._wait_done(self.win.self_test_dialog)


if __name__ == "__main__":
    unittest.main()
