"""Gamepad navigation in the real window, off-screen, with a fake backend instead of SDL."""
import os
import time
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QDialog
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover
    HAVE_QT, QT_ERROR = False, str(exc)


def _spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    QCoreApplication.processEvents()


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class Navigation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from lcc.core.audit import NullAuditLog
        from lcc.core.model import Effect, Result, RiskLevel, Status
        from lcc.core.registry import Category, Operation, Registry
        from lcc.core.service import OperationService
        from lcc.ui.main_window import MainWindow

        self.ran = []
        reg = Registry()

        def make(op_id, title, category):
            def run(_p, _c):
                self.ran.append(op_id)
                return Result(Status.OK, "done")
            reg.register(Operation(op_id, title, category, f"{title} summary.", RiskLevel.READ_ONLY,
                                   (Effect.READS_HARDWARE,), run))

        make("demo.one", "Alpha Disk", Category.STORAGE)
        make("demo.two", "Beta Disk", Category.STORAGE)
        make("demo.three", "Gamma Net", Category.NETWORK)
        self.win = MainWindow(reg, OperationService(reg, None, NullAuditLog()))
        self.win.show()
        self.win.activateWindow()
        _spin()
        self.nav = self.win.gamepad

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()  # so an old window can never hold focus in the next test
        _spin()

    def focused(self):
        return QApplication.focusWidget()

    def buttons(self):
        return [c.button for c in self.win.visible_cards()]

    def test_up_down_moves_through_run_buttons_and_search(self):
        b = self.buttons()
        self.assertEqual(len(b), 3)
        self.nav.dispatch("down")
        self.assertIs(self.focused(), b[0])
        for _ in range(4):
            self.nav.dispatch("down")
        self.assertIs(self.focused(), b[-1])  # clamps at the end
        self.nav.dispatch("up")
        self.assertIs(self.focused(), b[1])
        self.nav.dispatch("up")
        self.nav.dispatch("up")
        self.assertIs(self.focused(), self.win.search)
        self.nav.dispatch("up")  # above the search box: the Self-Test button (audit 2026-12-27)
        self.assertIs(self.focused(), self.win.self_test_button)
        self.nav.dispatch("up")
        self.assertIs(self.focused(), self.win.self_test_button)  # stays there
        self.nav.dispatch("down")
        self.assertIs(self.focused(), self.win.search)
        self.nav.dispatch("down")
        self.assertIs(self.focused(), b[0])

    def test_a_failed_driver_is_not_reported_as_working(self):  # audit 2026-12-27
        real = self.win.gamepad.driver
        self.win.gamepad.driver = Mock(failed=True)
        try:
            on, _count, why = self.win._gamepad_probe()
        finally:
            self.win.gamepad.driver = real
        self.assertFalse(on)
        self.assertIn("stopped after an error", why)

    def test_self_test_opens_and_closes_with_the_gamepad(self):
        self.win.search.setFocus()
        self.nav.dispatch("up")
        self.nav.dispatch("confirm")
        dialog = self.win.self_test_dialog
        self.assertIsNotNone(dialog)
        QApplication.processEvents()
        self.assertEqual(self.nav.context(), "selftest")
        self.nav.dispatch("back")  # B closes it (a running test is stopped first)
        for _ in range(200):
            QApplication.processEvents()
            if not dialog.isVisible():
                break
            time.sleep(0.02)
        self.assertFalse(dialog.isVisible())

    def test_confirm_presses_focused_run_button(self):
        self.nav.dispatch("confirm")  # nothing focused yet: only moves focus
        self.assertIs(self.focused(), self.buttons()[0])
        self.assertEqual(self.ran, [])
        self.nav.dispatch("down")
        self.nav.dispatch("confirm")
        for _ in range(100):
            if not self.win.running and self.ran:
                break
            _spin(20)
        self.assertEqual(self.ran, ["demo.two"])

    def test_tabs_switch_category_and_wrap(self):
        # Order: All operations, Favourites, Recent (Phase 2), then the categories.
        for _ in range(3):
            self.nav.dispatch("next_tab")
        _spin()
        self.assertEqual(self.win.sidebar.currentItem().text(), "Storage")
        self.assertEqual([c.op.id for c in self.win.visible_cards()], ["demo.one", "demo.two"])
        self.assertIs(self.focused(), self.buttons()[0])
        for _ in range(4):  # Storage -> Recent -> Favourites -> All -> wraps to the last category
            self.nav.dispatch("previous_tab")
        self.assertEqual(self.win.sidebar.currentRow(), self.win.sidebar.count() - 1)

    def test_tab_clears_search(self):
        self.win.search.setText("gamma")
        self.nav.dispatch("next_tab")
        self.assertEqual(self.win.search.text(), "")

    def test_search_and_back(self):
        self.nav.dispatch("focus_search")
        self.assertIs(self.focused(), self.win.search)
        self.win.search.setText("beta")
        self.assertEqual(len(self.buttons()), 1)
        self.nav.dispatch("back")
        _spin()
        self.assertEqual(self.win.search.text(), "")
        self.assertIs(self.focused(), self.buttons()[0])
        self.nav.dispatch("back")
        self.assertIs(self.focused(), self.win.sidebar)

    def test_legend_appears_on_first_use_with_device_labels(self):
        self.assertFalse(self.nav.legend.isVisibleTo(self.win))
        self.nav.driver = Mock()
        self.nav.driver.backend.button_labels = {"confirm": 5, "back": 6, "focus_search": 7}
        self.nav.dispatch("down")
        self.assertTrue(self.nav.legend.isVisibleTo(self.win))
        self.assertIn("✕ Run", self.nav.legend.text())
        self.nav.driver = None

    def test_disabled_run_buttons_are_skipped(self):
        self.win.visible_cards()[0].set_running(True)
        self.nav.dispatch("down")
        self.assertIs(self.focused(), self.buttons()[1])

    def test_context_is_none_when_modal_open_or_closed(self):
        self.assertEqual(self.nav.context(), "main")
        dialog = QDialog(self.win)
        dialog.setModal(True)
        dialog.show()
        _spin()
        self.assertIsNone(self.nav.context())
        dialog.close()
        self.nav.close()
        self.assertIsNone(self.nav.context())

    def test_driver_polls_fake_backend_and_dispatches(self):
        backend = Mock()
        backend.button_labels = {}
        backend.sample.return_value = [(1, set(), 0, 0, {})]
        self.assertTrue(self.nav.start(backend))
        self.assertFalse(self.nav.start(backend))  # only once
        _spin(80)
        backend.sample.return_value = [(1, {"down"}, 0, 0, {})]
        _spin(80)
        self.assertIs(self.focused(), self.buttons()[0])
        self.nav.close()
        backend.close.assert_called()
        self.assertFalse(self.nav.start(backend))

    def test_start_without_sdl_is_harmless(self):
        import builtins
        from unittest.mock import patch
        real_import = builtins.__import__

        def no_sdl(name, *args, **kwargs):
            if name == "lcc.input.sdl":
                raise OSError("libSDL3 missing")
            return real_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=no_sdl), patch("sys.stderr"):
            self.assertFalse(self.nav.start())
        self.assertIsNone(self.nav.driver)


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class Scheduler(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_false_return_stops_and_remove_is_idempotent(self):
        from lcc.ui.gamepad import QtScheduler
        sched = QtScheduler()
        calls = []
        sched.timeout_add(5, lambda: calls.append(1) or len(calls) < 3)
        _spin(120)
        self.assertEqual(len(calls), 3)
        source = sched.timeout_add(5, lambda: calls.append(2))
        sched.source_remove(source)
        sched.source_remove(source)
        _spin(40)
        self.assertNotIn(2, calls)


if __name__ == "__main__":
    unittest.main()
