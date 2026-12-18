"""Phase 2 in the real window, off-screen: favourites, recents, list choices, export,
accessible names, and keyboard-only and gamepad-only walkthroughs."""
import json
import os
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QCoreApplication, QEventLoop, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QLineEdit, QListWidget, QSpinBox,
                                   QTableWidget)
    HAVE_QT, QT_ERROR = True, ""
except ImportError as exc:  # pragma: no cover
    HAVE_QT, QT_ERROR = False, str(exc)


def _spin(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    QCoreApplication.processEvents()


def _wait(predicate, ms=5000):
    for _ in range(ms // 20):
        if predicate():
            return True
        _spin(20)
    return predicate()


@unittest.skipUnless(HAVE_QT, f"Qt unavailable: {QT_ERROR}")
class Phase2Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make_window(self, choices=None, choices_error=None, prefs_text=None):
        from lcc.core.audit import NullAuditLog
        from lcc.core.model import Effect, Result, RiskLevel, Status, Table
        from lcc.core.params import SYSTEMD_UNIT, Identifier, ParamSchema
        from lcc.core.prefs import MemoryPrefsStore
        from lcc.core.registry import Category, Operation, Registry
        from lcc.core.service import OperationService
        from lcc.ui.main_window import MainWindow

        self.ran = []
        reg = Registry()

        def plain(_p, _c):
            self.ran.append(("demo.plain", {}))
            return Result(Status.OK, "Plain done.", (Table("T", ("A",), (("=1+1",),)),), technical="demo")

        def logs(p, _c):
            self.ran.append(("demo.logs", dict(p)))
            return Result(Status.OK, f"Logs for {p['unit']}.")

        def provider(_ctx):
            if choices_error:
                raise RuntimeError(choices_error)
            return {"unit": choices if choices is not None else [("a.service", "A"), ("b.service", "B")]}

        reg.register(Operation("demo.plain", "Plain Check", Category.SYSTEM, "A plain read-only check.",
                               RiskLevel.READ_ONLY, (Effect.READS_SYSTEM_STATE,), plain))
        reg.register(Operation("demo.logs", "Logs For", Category.SYSTEM, "Pick a service and read its logs.",
                               RiskLevel.READ_ONLY, (Effect.READS_LOGS,), logs,
                               params=ParamSchema((Identifier("unit", "Service", SYSTEMD_UNIT),)),
                               choices=provider))
        self.store = MemoryPrefsStore(prefs_text)
        self.win = MainWindow(reg, OperationService(reg, None, NullAuditLog()), prefs_store=self.store)
        self.win.show()
        self.win.activateWindow()
        _spin()
        return self.win

    def tearDown(self):
        if getattr(self, "win", None) is not None:
            self.win.close()
            self.win.deleteLater()
            _spin()

    def select(self, name):
        self.win.sidebar.setCurrentRow([self.win.sidebar.item(i).text()
                                        for i in range(self.win.sidebar.count())].index(name))
        _spin()

    # -- favourites and recents ---------------------------------------------------

    def test_favourite_star_adds_to_favourites_view_and_saves(self):
        win = self.make_window()
        self.select("Favourites")
        self.assertEqual(win.visible_operations(), [])
        win.cards["demo.plain"].star.click()
        self.assertEqual(win.prefs.favourites, ("demo.plain",))
        self.assertEqual(self.store.saved[-1].favourites, ("demo.plain",))
        _spin()
        self.assertEqual([c.op.id for c in win.visible_cards()], ["demo.plain"])
        self.assertEqual(win.cards["demo.plain"].star.text(), "★")
        win.cards["demo.plain"].star.click()
        _spin()
        self.assertEqual(win.visible_cards(), [])

    def test_saved_favourites_load_and_unknown_ids_are_ignored(self):
        win = self.make_window(prefs_text=json.dumps({"favourites": ["demo.logs", "gone.op"], "recents": []}))
        self.select("Favourites")
        self.assertEqual([op.id for op in win.visible_operations()], ["demo.logs"])
        self.assertTrue(win.cards["demo.logs"].star.isChecked())

    def test_recent_lists_runs_newest_first(self):
        win = self.make_window()
        self.assertTrue(_wait(lambda: win.cards["demo.logs"].ready()))
        for op_id in ("demo.plain", "demo.logs"):
            win.run_operation(op_id)
            self.assertTrue(_wait(lambda: not win.running))
        self.select("Recent")
        self.assertEqual([op.id for op in win.visible_operations()], ["demo.logs", "demo.plain"])
        self.assertEqual(self.store.saved[-1].recents, ("demo.logs", "demo.plain"))

    # -- list choices -------------------------------------------------------------------

    def test_list_is_loaded_and_the_chosen_value_is_run(self):
        win = self.make_window()
        card = win.cards["demo.logs"]
        combo = card.param_widgets["unit"]
        self.assertTrue(_wait(lambda: combo.isEnabled()))
        self.assertEqual([combo.itemText(i) for i in range(combo.count())], ["A", "B"])
        combo.setCurrentIndex(1)
        card.button.click()
        self.assertTrue(_wait(lambda: not win.running and self.ran))
        self.assertEqual(self.ran, [("demo.logs", {"unit": "b.service"})])
        self.assertIn("b.service", win.result_view.status_label.text())

    def test_list_failure_is_shown_and_run_stays_off(self):
        win = self.make_window(choices_error="systemd is not reachable")
        card = win.cards["demo.logs"]
        self.assertTrue(_wait(lambda: card.choices_note.isVisibleTo(card)))
        self.assertIn("systemd is not reachable", card.choices_note.text())
        self.assertFalse(card.button.isEnabled())

    def test_empty_list_says_so(self):
        win = self.make_window(choices=[])
        card = win.cards["demo.logs"]
        self.assertTrue(_wait(lambda: card.choices_note.isVisibleTo(card)))
        self.assertIn("nothing to choose", card.choices_note.text())
        self.assertFalse(card.button.isEnabled())

    # -- copy and export ------------------------------------------------------------------

    def test_copy_and_export(self):
        win = self.make_window()
        rv = win.result_view
        self.assertFalse(rv.export_button.isEnabled())
        win.run_operation("demo.plain")
        self.assertTrue(_wait(lambda: not win.running))
        self.assertTrue(rv.export_button.isEnabled())
        rv.copy_result()
        self.assertIn("# Plain Check", QApplication.clipboard().text())
        with tempfile.TemporaryDirectory() as d:
            for name, check in (("r.md", "**OK:** Plain done."), ("r.json", '"status": "ok"'), ("r.csv", "'=1+1")):
                path = os.path.join(d, name)
                rv.export_to(path)
                with open(path, encoding="utf-8") as fh:
                    self.assertIn(check, fh.read())

    # -- accessibility --------------------------------------------------------------------

    def test_every_interactive_widget_has_an_accessible_name_or_text(self):
        win = self.make_window()
        self.assertTrue(_wait(lambda: win.cards["demo.logs"].ready()))
        win.run_operation("demo.plain")
        self.assertTrue(_wait(lambda: not win.running))
        missing = []
        kinds = (QAbstractButton, QComboBox, QSpinBox, QLineEdit, QListWidget, QTableWidget)
        widgets = [w for w in {id(w): w for kind in kinds for w in win.findChildren(kind)}.values()]
        self.assertGreater(len([w for w in widgets if w.isVisibleTo(win)]), 10)  # the check really looked
        for w in widgets:
            if not w.isVisibleTo(win):
                continue
            if isinstance(w, QLineEdit) and isinstance(w.parentWidget(), (QComboBox, QSpinBox)):
                continue  # the editor inside a picker is named by its picker
            if not (w.accessibleName() or (isinstance(w, QAbstractButton) and w.text())):
                missing.append(f"{type(w).__name__} {w.objectName()!r} {getattr(w, 'text', lambda: '')()!r}")
        self.assertEqual(missing, [])

    def test_status_is_given_in_words_not_only_colour(self):
        win = self.make_window()
        win.run_operation("demo.plain")
        self.assertTrue(_wait(lambda: not win.running))
        self.assertTrue(win.result_view.status_label.accessibleName().startswith("OK:"))
        self.assertIn("OK", win.result_view.meta_label.text())

    # -- walkthroughs -----------------------------------------------------------------------

    def test_search_never_leaves_stray_card_windows(self):
        win = self.make_window()
        for text in ("p", "pl", "pla", "", "logs", "x", ""):
            win.search.setText(text)
        _spin()
        stray = [w for w in QApplication.topLevelWidgets() if w.isVisible() and w is not win]
        self.assertEqual(stray, [])

    def test_keyboard_only_walkthrough(self):
        """Ctrl+K to search, type, Tab to the result's Run button, Space to run, Tab reaches the star."""
        win = self.make_window()
        self.assertTrue(_wait(lambda: win.cards["demo.logs"].ready()))
        QTest.keyClick(win, Qt.Key_K, Qt.ControlModifier)
        self.assertIs(QApplication.focusWidget(), win.search)
        QTest.keyClicks(win.search, "plain")
        _spin()
        card = win.cards["demo.plain"]
        reached = []
        for _ in range(25):
            QTest.keyClick(QApplication.focusWidget(), Qt.Key_Tab)
            reached.append(QApplication.focusWidget())
            if QApplication.focusWidget() is card.button:
                break
        self.assertIn(card.star, reached)
        self.assertIs(QApplication.focusWidget(), card.button)
        QTest.keyClick(card.button, Qt.Key_Space)
        self.assertTrue(_wait(lambda: not win.running and self.ran))
        self.assertEqual(self.ran, [("demo.plain", {})])

    def test_gamepad_only_walkthrough(self):
        """RB to a category, down to the list, right to change it, A to Run, A again to run it, Y to favourite."""
        win = self.make_window()
        nav = win.gamepad
        self.assertTrue(_wait(lambda: win.cards["demo.logs"].ready()))
        names = [win.sidebar.item(i).text() for i in range(win.sidebar.count())]
        for _ in range(names.index("System")):
            nav.dispatch("next_tab")
        _spin()
        self.assertEqual(win.sidebar.currentItem().text(), "System")
        targets = nav.targets()
        combo = win.cards["demo.logs"].param_widgets["unit"]
        self.assertIn(combo, targets)
        while QApplication.focusWidget() is not combo:
            nav.dispatch("down")
        nav.dispatch("right")
        self.assertEqual(combo.currentData(), "b.service")
        nav.dispatch("right")  # clamps at the end
        self.assertEqual(combo.currentData(), "b.service")
        nav.dispatch("confirm")  # from a picker, A moves to that card's Run button
        self.assertIs(QApplication.focusWidget(), win.cards["demo.logs"].button)
        nav.dispatch("toggle_favourite")
        self.assertEqual(win.prefs.favourites, ("demo.logs",))
        nav.dispatch("confirm")
        self.assertTrue(_wait(lambda: not win.running and self.ran))
        self.assertEqual(self.ran, [("demo.logs", {"unit": "b.service"})])
        nav.dispatch("left")  # left/right do nothing away from a picker
        self.assertTrue(win.cards["demo.logs"].star.isChecked())


if __name__ == "__main__":
    unittest.main()
