"""Start the real window off-screen, search, run an operation and check the result renders."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QTableWidget
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover - e.g. PySide6 or libEGL missing
    HAVE_QT, QT_ERROR = False, str(exc)


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class Smoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from lcc.core.audit import NullAuditLog
        from lcc.core.model import Effect, Result, RiskLevel, Status, Table
        from lcc.core.registry import Category, Operation, Registry, Reversibility
        from lcc.core.service import OperationService
        from lcc.operations import build_registry
        from lcc.ui.main_window import MainWindow

        self.real = build_registry()
        reg = Registry()
        reg.register(Operation("demo.table", "Demo Drives", Category.STORAGE, "Shows a demo table of drives.",
                               RiskLevel.READ_ONLY, (Effect.READS_HARDWARE,),
                               lambda p, c: Result(Status.WARNING, "One drive is nearly full.",
                                                   (Table("Drives", ("Name", "Free"), (("sda", "1%"),),
                                                          (Status.WARNING,)),), technical="demo")))
        reg.register(Operation("demo.write", "Demo Write", Category.SYSTEM, "Would change something (refused).",
                               RiskLevel.MODERATE, (Effect.READS_SYSTEM_STATE,),
                               lambda p, c: Result(Status.OK, "should never run"),
                               reversible=Reversibility.NONE, preview=lambda p, c: Result(Status.OK, "p"),
                               fingerprint=lambda p, c: "same"))
        # Phase 3: the app's default session is read-only, so the moderate demo op is refused.
        self.service = OperationService(reg, None, NullAuditLog(), max_risk=RiskLevel.READ_ONLY)
        self.win = MainWindow(reg, self.service)
        self.win.show()

    def tearDown(self):
        self.win.close()

    def _wait_idle(self, timeout_ms=5000):
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(20)
        timer.timeout.connect(lambda: (not self.win.running) and loop.quit())
        timer.start()
        QTimer.singleShot(timeout_ms, loop.quit)
        loop.exec()
        QCoreApplication.processEvents()

    def test_catalogue_and_search(self):
        self.assertEqual(len(self.win.visible_operations()), 2)
        self.win.search.setText("drives")
        self.assertEqual([o.id for o in self.win.visible_operations()], ["demo.table"])

    def test_run_shows_structured_result(self):
        self.win.run_operation("demo.table")
        self._wait_idle()
        self.assertIn("nearly full", self.win.result_view.status_label.text())
        tables = self.win.result_view.findChildren(QTableWidget)
        self.assertTrue(any(t.item(0, 0) and t.item(0, 0).text() == "sda" for t in tables))

    def test_refused_operation_never_runs(self):
        self.win.run_operation("demo.write")
        self._wait_idle()
        self.assertIn("Not allowed", self.win.result_view.status_label.text())
        self.assertNotIn("should never run", self.win.result_view.status_label.text())

    def test_table_keeps_operation_order_until_user_sorts(self):
        from lcc.core.model import Table
        from lcc.ui.result_view import render_table
        rows = (("vdh",), ("vda",), ("    └ vda1",))
        widget = render_table(Table("Devices", ("Device",), rows))
        table = widget.findChild(QTableWidget)
        self.assertEqual([table.item(i, 0).text() for i in range(3)], [r[0] for r in rows])

    def test_real_catalogue_loads_in_window(self):
        from lcc.ui.main_window import MainWindow
        w = MainWindow(self.real, self.service)
        # 25 + 6 maintenance (Phase 3) + 5 service operations (Phase 4) + 1 PackageKit check (Phase 6)
        self.assertEqual(len(w.visible_operations()), 37)
        w.close()


if __name__ == "__main__":
    unittest.main()
