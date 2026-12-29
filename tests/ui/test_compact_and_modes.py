"""The compact list, operation icons, category headings and the Mode button, off-screen."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QLabel
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover
    HAVE_QT, QT_ERROR = False, str(exc)

from tests.ui.test_confirm_ui import _spin_until


class _Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self, ceiling=None):
        from lcc.core.audit import NullAuditLog
        from lcc.core.model import RiskLevel
        from lcc.core.service import OperationService
        from lcc.operations import build_registry
        from lcc.ui.main_window import MainWindow
        reg = build_registry()
        self.win = MainWindow(reg, OperationService(reg, None, NullAuditLog(),
                                                    max_risk=RiskLevel.READ_ONLY if ceiling is None else ceiling))
        self.launched = []
        self.win.launch = lambda args: (self.launched.append(args), True)[1]
        self.win.show()
        return self.win

    def tearDown(self):
        self.win.close()
        self.win.deleteLater()
        _spin_until(lambda: False, 50)



@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class CompactAndModes(_Window):
    def test_every_operation_has_an_icon(self):
        from lcc.operations import build_registry
        from lcc.ui.icons import CATEGORY_ICONS, OPERATION_ICONS
        from lcc.core.registry import Category
        self.make()
        missing = [op.id for op in build_registry().all() if op.id not in OPERATION_ICONS]
        self.assertEqual(missing, [])
        self.assertEqual(set(CATEGORY_ICONS), set(Category))

    def test_compact_by_default_and_the_switch_shows_descriptions(self):
        win = self.make()
        card = win.cards["storage.health"]
        self.assertTrue(win.compact_toggle.isChecked())
        self.assertFalse(card.summary.isVisible())
        self.assertTrue(card.button.isVisible())
        self.assertIn("health", card.toolTip().lower())
        win.compact_toggle.setChecked(False)
        self.assertTrue(card.summary.isVisible())
        self.assertTrue(card.button.isVisible())

    def test_all_operations_has_a_heading_per_category_and_search_does_not(self):
        from lcc.core.registry import Category
        win = self.make()
        def headings():
            return [w.text() for i in range(win.card_layout.count())
                    if isinstance(w := win.card_layout.itemAt(i).widget(), QLabel) and w.isVisible()]
        order = list(dict.fromkeys(op.category for op in win.visible_operations()))
        self.assertEqual(sorted(order, key=list(Category).index), sorted(Category, key=list(Category).index))
        self.assertEqual(headings(), [f"<b>{c.value}</b>" for c in order])
        loose = [w for w in win.card_layout.parentWidget().findChildren(QLabel)
                 if w.isVisible() and w.text().startswith("<b>") and win.card_layout.indexOf(w) < 0
                 and w.parentWidget() is win.card_layout.parentWidget()]
        self.assertEqual(loose, [])  # no heading from an earlier rebuild left showing
        win.search.setText("disk")
        win.refresh_cards()
        self.assertEqual(headings(), [])

    def test_mode_change_asks_then_restarts_with_the_switch(self):
        from lcc.core.model import RiskLevel
        win = self.make()
        self.assertIn("Read-only", win.mode_button.text())
        win.confirm_mode = lambda *a: False
        self.assertFalse(win.change_mode(RiskLevel.MODERATE))
        self.assertEqual(self.launched, [])
        win.confirm_mode = lambda *a: True
        self.assertTrue(win.change_mode(RiskLevel.HIGH))
        self.assertEqual(self.launched, [["--advanced"]])

    def test_mode_change_back_to_read_only_uses_no_switch(self):
        from lcc.core.model import RiskLevel
        win = self.make(RiskLevel.MODERATE)
        self.assertIn("Maintenance", win.mode_button.text())
        win.confirm_mode = lambda *a: True
        self.assertFalse(win.change_mode(RiskLevel.MODERATE))  # already in it: nothing happens
        self.assertTrue(win.change_mode(RiskLevel.READ_ONLY))
        self.assertEqual(self.launched, [[]])

    def test_no_mode_reaches_destructive(self):
        from lcc.core.model import RiskLevel
        from lcc.ui.app import parse_args, session_ceiling
        from lcc.ui.main_window import MODES
        self.make()
        for risk, _name, args, _d in MODES:
            self.assertLessEqual(risk, RiskLevel.HIGH)
            self.assertIs(session_ceiling(parse_args(list(args))[0]), risk)


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class RestartAfterUpdate(_Window):
    def test_success_offers_a_restart_in_the_same_mode(self):
        from lcc.core.model import Result, RiskLevel, Status
        win = self.make(RiskLevel.MODERATE)
        asked = []
        win.confirm_restart = lambda: (asked.append(1), True)[1]
        win._finished("maintenance.update_self", Result(Status.FAILED, "no"), 1.0)
        self.assertEqual((asked, self.launched), ([], []))
        win._finished("maintenance.update_self", Result(Status.OK, "Updated."), 1.0)
        self.assertEqual((asked, self.launched), ([1], [["--enable-maintenance"]]))

    def test_later_does_nothing(self):
        from lcc.core.model import Result, RiskLevel, Status
        win = self.make(RiskLevel.MODERATE)
        win.confirm_restart = lambda: False
        win._finished("maintenance.update_self", Result(Status.OK, "Updated."), 1.0)
        self.assertEqual(self.launched, [])
