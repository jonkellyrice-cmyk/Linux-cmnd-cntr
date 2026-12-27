"""Phase 3 in the real window, off-screen: preview, confirm dialog, cancel, run, maintenance off,
and the gamepad inside the dialog. Operations here are fakes; nothing real is changed."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover
    HAVE_QT, QT_ERROR = False, str(exc)


def _spin_until(cond, timeout_ms=5000):
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda: cond() and loop.quit())
    timer.start()
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    QCoreApplication.processEvents()
    return cond()


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class ConfirmFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, ceiling=None, preview_status=None):
        from lcc.core.audit import NullAuditLog
        from lcc.core.model import Effect, Result, RiskLevel, Status
        from lcc.core.registry import Category, Operation, Registry, Reversibility
        from lcc.core.service import OperationService
        from lcc.ui.main_window import MainWindow

        self.ran = []
        reg = Registry()
        status = preview_status or Status.OK

        def run(_p, _c):
            self.ran.append("change")
            return Result(Status.OK, "Changed.")
        reg.register(Operation("demo.change", "Demo Change", Category.MAINTENANCE, "Changes a demo thing.",
                               RiskLevel.MODERATE, (Effect.CHANGES_APPS,), run, reversible=Reversibility.UNDO,
                               preview=lambda p, c: Result(status, "Would change the demo thing."),
                               fingerprint=lambda p, c: "same", undo_hint="Change it back."))
        reg.register(Operation("demo.tidy", "Demo Tidy", Category.MAINTENANCE, "Tidies a demo thing.",
                               RiskLevel.LOW, (Effect.DELETES_CACHE,),
                               lambda p, c: (self.ran.append("tidy"), Result(Status.OK, "Tidied."))[1],
                               reversible=Reversibility.NONE))
        svc = OperationService(reg, None, NullAuditLog(),
                               max_risk=RiskLevel.MODERATE if ceiling is None else ceiling)
        self.win = MainWindow(reg, svc)
        self.win.show()
        self.win.activateWindow()
        return self.win

    def tearDown(self):
        win = getattr(self, "win", None)
        if win is not None:
            if win.confirm_dialog is not None:
                win.confirm_dialog.reject()
            win.close()
            win.deleteLater()
            _spin_until(lambda: False, 50)

    def dialog(self):
        self.assertTrue(_spin_until(lambda: self.win.confirm_dialog is not None
                                    and self.win.confirm_dialog.isVisible()))
        return self.win.confirm_dialog

    def idle(self):
        self.assertTrue(_spin_until(lambda: not self.win.running and self.win.confirm_dialog is None))

    def test_cancel_changes_nothing(self):
        self.make().run_operation("demo.change")
        d = self.dialog()
        self.assertIn("Would change", d.preview_view.status_label.text())
        self.assertIs(QApplication.focusWidget(), d.cancel_button)  # safe default
        d.reject()
        self.idle()
        self.assertEqual(self.ran, [])
        self.assertIn("Cancelled", self.win.result_view.status_label.text())

    def test_confirm_runs_once_and_shows_receipt(self):
        self.make().run_operation("demo.change")
        self.dialog().confirm_button.click()
        self.idle()
        self.assertEqual(self.ran, ["change"])
        self.assertIn("Changed", self.win.result_view.status_label.text())
        self.assertEqual(self.win.result_view.current[1].sections[-1].title, "Receipt")

    def test_failed_preview_opens_no_dialog(self):
        from lcc.core.model import Status
        self.make(preview_status=Status.FAILED).run_operation("demo.change")
        self.idle()
        self.assertIsNone(self.win.confirm_dialog)
        self.assertIn("Nothing was done", self.win.result_view.status_label.text())
        self.assertEqual(self.ran, [])

    def test_low_runs_without_dialog(self):
        self.make().run_operation("demo.tidy")
        self.idle()
        self.assertEqual(self.ran, ["tidy"])

    def test_maintenance_off_disables_cards_and_service_refuses(self):
        from lcc.core.model import RiskLevel
        win = self.make(ceiling=RiskLevel.READ_ONLY)
        for op_id in ("demo.change", "demo.tidy"):
            card = win.cards[op_id]
            self.assertFalse(card.button.isEnabled())
            self.assertIn("--enable-maintenance", card.allowed_note.text())
            win.run_operation(op_id)  # even if called directly, the service says no
            self.idle()
            self.assertIn("Not allowed", win.result_view.status_label.text())
        self.assertEqual(self.ran, [])

    def test_gamepad_in_dialog(self):
        win = self.make()
        nav = win.gamepad
        win.run_operation("demo.change")
        d = self.dialog()
        self.assertEqual(nav.context(), "confirm")
        nav.dispatch("confirm")  # focus starts on Cancel: confirming straight away cancels
        self.idle()
        self.assertEqual(self.ran, [])
        win.run_operation("demo.change")
        d = self.dialog()
        nav.dispatch("back")
        self.idle()
        self.assertEqual(self.ran, [])
        win.run_operation("demo.change")
        d = self.dialog()
        nav.dispatch("right")
        self.assertIs(QApplication.focusWidget(), d.confirm_button)
        nav.dispatch("confirm")
        self.idle()
        self.assertEqual(self.ran, ["change"])

    def test_session_ceiling_from_command_line(self):
        from lcc.core.model import RiskLevel
        from lcc.ui.app import parse_args, session_ceiling
        args, rest = parse_args(["-platform", "offscreen"])
        self.assertIs(session_ceiling(args), RiskLevel.READ_ONLY)
        self.assertEqual(rest, ["-platform", "offscreen"])
        args, _ = parse_args(["--enable-maintenance"])
        self.assertIs(session_ceiling(args), RiskLevel.MODERATE)
        self.win = None


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE_QT, f"PySide6 not available: {QT_ERROR}")
class OneAtATime(unittest.TestCase):  # audit 2026-12-27
    def setUp(self):
        from lcc.core.audit import NullAuditLog
        from lcc.core.model import Effect, Result, RiskLevel, Status
        from lcc.core.registry import Category, Operation, Registry, Reversibility
        from lcc.core.service import OperationService
        from lcc.ui.main_window import MainWindow
        self.app = QApplication.instance() or QApplication([])
        self.ran = []
        reg = Registry()
        for name in ("a", "b"):
            reg.register(Operation(f"demo.{name}", f"Demo {name}", Category.MAINTENANCE, "Changes a demo thing.",
                                   RiskLevel.MODERATE, (Effect.CHANGES_APPS,),
                                   lambda p, c, n=name: self.ran.append(n) or Result(Status.OK, "Changed."),
                                   reversible=Reversibility.UNDO,
                                   preview=lambda p, c: Result(Status.WARNING, "Would change."),
                                   fingerprint=lambda p, c: "same", undo_hint="u"))
        self.service = OperationService(reg, None, NullAuditLog(), max_risk=RiskLevel.MODERATE)
        self.win = MainWindow(reg, self.service)
        self.win.show()

    def tearDown(self):
        if self.win.confirm_dialog is not None:
            self.win.confirm_dialog.reject()
        self.win.ask_to_close = lambda titles: True
        self.win.close()

    def wait(self, cond, seconds=5):
        return _spin_until(cond, int(seconds * 1000))

    def test_second_preview_waits_for_the_first(self):
        self.win.run_operation("demo.a")
        self.win.run_operation("demo.b")  # while a's preview is being made
        self.assertTrue(self.wait(lambda: self.win.confirm_dialog is not None))
        self.wait(lambda: False, 0.3)
        from lcc.ui.confirm_dialog import ConfirmDialog
        dialogs = [w for w in self.app.topLevelWidgets() if isinstance(w, ConfirmDialog) and w.isVisible()]
        self.assertEqual(len(dialogs), 1)
        self.assertEqual(self.win.confirm_dialog.op.id, "demo.a")
        self.assertEqual(self.ran, [])

    def test_closing_during_a_change_asks_first(self):
        asked = []
        self.win.running.add("demo.a")
        self.win.ask_to_close = lambda titles: asked.append(titles) or False
        self.win.close()
        self.assertTrue(self.win.isVisible())
        self.assertEqual(asked, [["Demo a"]])
        self.win.running.discard("demo.a")
