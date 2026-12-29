"""Main window: category sidebar, search, operation cards and the result pane."""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget)

from lcc.core.model import Result, RiskLevel, Status
from lcc.core.prefs import MemoryPrefsStore, PrefsStore
from lcc.core.registry import Category, Registry
from lcc.core.service import CONFIRM_AT, OperationRefused, OperationService
from lcc.ui.confirm_dialog import ConfirmDialog
from lcc.ui.gamepad import GamepadNavigator
from lcc.ui.operation_card import OperationCard
from lcc.ui.result_view import ResultView
from lcc.ui.theme import RISK_COLOURS, rgba

APP_TITLE = "Linux Command Center"
_ALL = "All operations"
_FAVOURITES = "Favourites"
_RECENT = "Recent"
_CATEGORY_ICONS = {
    Category.STORAGE: "drive-harddisk", Category.HARDWARE: "computer", Category.GRAPHICS: "video-display",
    Category.PROCESSES: "utilities-system-monitor", Category.NETWORK: "network-wired",
    Category.SOFTWARE: "system-software-install", Category.SYSTEM: "preferences-system",
    Category.MAINTENANCE: "system-software-update",
    Category.ADVANCED: "preferences-system-services",
}


class _Signals(QObject):
    finished = Signal(str, object, float)
    options = Signal(str, object, str)
    previewed = Signal(str, object, str)


class _Job(QRunnable):
    """Runs one operation through the service on a worker thread."""

    def __init__(self, service: OperationService, op_id: str, params: dict | None = None,
                 confirmation: str | None = None, typed: str | None = None) -> None:
        super().__init__()
        self.service, self.op_id, self.params = service, op_id, params or {}
        self.confirmation = confirmation
        self.typed = typed
        self.signals = _Signals()

    def run(self) -> None:
        start = time.monotonic()
        try:
            result, _receipt = self.service.run(self.op_id, self.params, confirmation=self.confirmation,
                                             typed=self.typed)
        except OperationRefused as exc:
            result = Result(Status.FAILED, f"Not allowed: {exc}")
        except Exception as exc:  # noqa: BLE001 - never crash the UI
            result = Result(Status.FAILED, "Something went wrong.", technical=f"{type(exc).__name__}: {exc}")
        self.signals.finished.emit(self.op_id, result, time.monotonic() - start)


class _OptionsJob(QRunnable):
    """Reads the choices for an operation's list parameters on a worker thread."""

    def __init__(self, service: OperationService, op_id: str) -> None:
        super().__init__()
        self.service, self.op_id = service, op_id
        self.signals = _Signals()

    def run(self) -> None:
        try:
            choices, message = self.service.options(self.op_id)
        except OperationRefused as exc:
            choices, message = {}, str(exc)
        except Exception as exc:  # noqa: BLE001
            choices, message = {}, f"{type(exc).__name__}: {exc}"
        self.signals.options.emit(self.op_id, choices, message)


class _PreviewJob(QRunnable):
    """Phase 3: makes an operation's read-only preview and confirmation token on a worker thread."""

    def __init__(self, service: OperationService, op_id: str, params: dict) -> None:
        super().__init__()
        self.service, self.op_id, self.params = service, op_id, params
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result, token = self.service.preview(self.op_id, self.params)
        except OperationRefused as exc:
            result, token = Result(Status.FAILED, f"Not allowed: {exc}"), ""
        except Exception as exc:  # noqa: BLE001
            result, token = Result(Status.FAILED, "The preview failed.", technical=f"{type(exc).__name__}: {exc}"), ""
        self.signals.previewed.emit(self.op_id, result, token)


MAINTENANCE_OFF_NOTE = ("Maintenance is off. To use this, start the app with maintenance turned on "
                        "(linux-command-center --enable-maintenance).")
ADVANCED_OFF_NOTE = ("Advanced Mode is off. To use this, start the app in Advanced Mode "
                     "(linux-command-center --advanced).")
ADVANCED_BANNER = ("Advanced Mode is on. Operations marked “High risk” can stop or change parts of the system. "
                   "Each one is previewed and needs your confirmation and the system's permission.")


def off_note(risk: RiskLevel) -> str:
    return ADVANCED_OFF_NOTE if risk >= RiskLevel.HIGH else MAINTENANCE_OFF_NOTE


class MainWindow(QMainWindow):
    def __init__(self, registry: Registry, service: OperationService, subtitle: str = "",
                 prefs_store: PrefsStore | None = None) -> None:
        super().__init__()
        self.registry, self.service = registry, service
        # Phase 2: favourites and recents. Tests get an in-memory store; the app passes the real one.
        self.prefs_store = prefs_store or MemoryPrefsStore()
        self.prefs = self.prefs_store.load(op.id for op in registry.all())
        self.loading_choices: set[str] = set()
        self.cards: dict[str, OperationCard] = {}
        self.running: set[str] = set()
        self.confirm_dialog: ConfirmDialog | None = None  # Phase 3: at most one open
        self._previewing: str | None = None  # the operation whose preview is being made
        self._preview_params: dict[str, dict] = {}
        self.pool = QThreadPool(self)
        self.setWindowTitle(APP_TITLE)
        self.resize(1200, 820)

        # Sidebar
        self.sidebar = QListWidget()
        self.sidebar.setAccessibleName("Categories")
        self.sidebar.setMaximumWidth(230)
        for name, icon in ([(_ALL, "view-list-details"), (_FAVOURITES, "starred"), (_RECENT, "document-open-recent")]
                           + [(c.value, _CATEGORY_ICONS[c]) for c in Category]):
            item = QListWidgetItem(QIcon.fromTheme(icon), name)
            self.sidebar.addItem(item)
        self.sidebar.currentTextChanged.connect(lambda _t: self.refresh_cards())

        # Search + cards
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search operations (Ctrl+K)…  e.g. “disk”, “nvidia”, “slow”")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search operations")
        self.search.textChanged.connect(lambda _t: self.refresh_cards())
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence.Find, self, activated=self.search.setFocus)

        self.heading = QLabel()
        self.card_host = QWidget()
        self.card_layout = QVBoxLayout(self.card_host)
        self.card_layout.setAlignment(Qt.AlignTop)
        self.card_scroll = card_scroll = QScrollArea()
        card_scroll.setWidgetResizable(True)
        card_scroll.setWidget(self.card_host)

        middle = QWidget()
        mlay = QVBoxLayout(middle)
        # Phase 4: always visible while the session may run high-risk operations.
        self.advanced_banner = QLabel(ADVANCED_BANNER)
        self.advanced_banner.setWordWrap(True)
        self.advanced_banner.setAccessibleName("Advanced Mode is on")
        self.advanced_banner.setStyleSheet(
            f"QLabel {{ border-left: 6px solid {rgba(RISK_COLOURS[RiskLevel.HIGH], 255)};"
            f" background: {rgba(RISK_COLOURS[RiskLevel.HIGH], 30)}; padding: 6px; }}")
        self.advanced_banner.setVisible(service.max_risk >= RiskLevel.HIGH)
        mlay.addWidget(self.advanced_banner)
        # Phase 7: the one-button self-test, always visible beside the search box.
        self.self_test_button = QPushButton("Self-Test")
        self.self_test_button.setIcon(QIcon.fromTheme("system-run"))
        self.self_test_button.setToolTip("Check that everything works and get a report to copy (Ctrl+T). "
                                         "Changes nothing.")
        self.self_test_button.setAccessibleName("Run the self-test")
        self.self_test_button.clicked.connect(self.open_self_test)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=self.open_self_test)
        self.self_test_dialog = None
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.self_test_button)
        mlay.addLayout(top)
        mlay.addWidget(self.heading)
        mlay.addWidget(card_scroll, 1)

        self.result_view = ResultView()
        right = QSplitter(Qt.Vertical)
        right.addWidget(middle)
        right.addWidget(self.result_view)
        right.setStretchFactor(0, 2)
        right.setStretchFactor(1, 3)

        main = QSplitter(Qt.Horizontal)
        main.addWidget(self.sidebar)
        main.addWidget(right)
        main.setStretchFactor(1, 1)
        self.setCentralWidget(main)
        if subtitle:
            self.statusBar().showMessage(subtitle)

        self.sidebar.setCurrentRow(0)
        self.refresh_cards()
        # Gamepad input; started by the app (lcc.ui.app), not in tests.
        self.gamepad = GamepadNavigator(self)

    # -- Phase 7: self-test ---------------------------------------------------

    def open_self_test(self) -> None:
        from lcc.ui.self_test import SelfTestDialog
        dialog = self.self_test_dialog
        if dialog is not None and (dialog.isVisible() or not dialog.is_finished):
            # One self-test at a time: a run that is still going (or still stopping) is shown again.
            dialog.open()
            dialog.raise_()
            return
        gamepad = self._gamepad_probe()  # read here, on the window's own thread
        self.self_test_dialog = SelfTestDialog(self.registry, self.service, lambda: gamepad, self, self.pool)
        self.self_test_dialog.open()

    def _gamepad_probe(self):
        driver = self.gamepad.driver
        if driver is None:
            return False, 0, "the SDL3 library could not be loaded, or gamepad support was not started"
        if getattr(driver, "failed", False):
            return False, 0, "gamepad support stopped after an error from the SDL3 library"
        return True, len(getattr(driver.backend, "gamepads", {}) or {}), ""

    # -- catalogue ------------------------------------------------------------

    def visible_operations(self):
        text = self.search.text().strip()
        current = self.sidebar.currentItem().text() if self.sidebar.currentItem() else _ALL
        if not text and current in (_FAVOURITES, _RECENT):
            ids = self.prefs.favourites if current == _FAVOURITES else self.prefs.recents
            return [self.registry.get(i) for i in ids]
        ops = self.registry.search(text)
        if not text and current != _ALL:  # searching always looks everywhere
            ops = [op for op in ops if op.category.value == current]
        return ops

    def refresh_cards(self) -> None:
        while self.card_layout.count():
            w = self.card_layout.takeAt(0).widget()
            if w is None:
                continue
            if isinstance(w, OperationCard):
                # Hide, never detach: Qt shows a re-added widget on the next event-loop turn,
                # and a card detached before that would appear as its own stray window.
                w.hide()
            else:
                w.deleteLater()
        ops = self.visible_operations()
        text = self.search.text().strip()
        current = self.sidebar.currentItem().text() if self.sidebar.currentItem() else _ALL
        self.heading.setText(f"<b>{len(ops)} result(s) for “{text}”</b>" if text else f"<b>{current}</b>")
        for op in ops:
            card = self.cards.get(op.id)
            if card is None:
                card = OperationCard(op)
                card.run_requested.connect(self.run_operation)
                card.favourite_toggled.connect(self.toggle_favourite)
                self.cards[op.id] = card
            card.set_running(op.id in self.running)
            card.set_allowed(op.risk <= self.service.max_risk, off_note(op.risk))
            card.set_favourite(op.id in self.prefs.favourites)
            self.card_layout.addWidget(card)
            card.show()
            if card.needs_choices() and card.allowed:
                self.load_choices(op.id)
        if not ops:
            empty = {_FAVOURITES: "No favourites yet. Press ☆ on an operation to add it here.",
                     _RECENT: "Nothing has been run yet."}.get("" if text else current,
                                                                "No operations match. Try a different word.")
            self.card_layout.addWidget(QLabel(empty))

    def visible_cards(self) -> list[OperationCard]:
        items = (self.card_layout.itemAt(i).widget() for i in range(self.card_layout.count()))
        return [w for w in items if isinstance(w, OperationCard)]

    # -- running --------------------------------------------------------------

    def run_operation(self, op_id: str) -> None:
        # One preview or confirmation at a time: a second would open a second confirmation.
        if op_id in self.running or self.confirm_dialog is not None or self._previewing is not None:
            return
        op = self.registry.get(op_id)
        card = self.cards.get(op_id)
        params = card.values() if card is not None else {}
        self._set_running(op_id, True)
        self._last_requested = op_id
        # Phase 3: a moderate operation is previewed and confirmed first. Anything over the
        # session ceiling goes straight to the service, which refuses it.
        if CONFIRM_AT <= op.risk <= self.service.max_risk:
            self.result_view.show_running(f"Preview: {op.title}")
            job = _PreviewJob(self.service, op_id, params)
            self._previewing = op_id
            self._preview_params[op_id] = params
            job.signals.previewed.connect(self._previewed)  # a bound slot, so it runs on the GUI thread
            self.pool.start(job)
            return
        self._start_run(op_id, params)

    def _set_running(self, op_id: str, on: bool) -> None:
        (self.running.add if on else self.running.discard)(op_id)
        if op_id in self.cards:
            self.cards[op_id].set_running(on)

    def _start_run(self, op_id: str, params: dict, confirmation: str | None = None,
                   typed: str | None = None) -> None:
        op = self.registry.get(op_id)
        note = "This can take several minutes. You can keep using the app." if op.risk >= RiskLevel.LOW else ""
        self.result_view.show_running(op.title, note)
        job = _Job(self.service, op_id, params, confirmation, typed)
        job.signals.finished.connect(self._finished)
        self.pool.start(job)

    def _previewed(self, op_id: str, result: Result, token: str) -> None:
        op = self.registry.get(op_id)
        params = self._preview_params.pop(op_id, {})
        self._previewing = None
        if not token:
            self._set_running(op_id, False)
            self.result_view.show_result(f"{op.title} (preview)", Result(
                result.status, f"Nothing was done. {result.summary}", result.sections,
                result.technical, result.raw_output))
            return
        dialog = self.confirm_dialog = ConfirmDialog(op, result, self, phrase=self.service.phrase_for(token))

        def done(code: int) -> None:
            typed = dialog.typed_text()
            if self.confirm_dialog is dialog:
                self.confirm_dialog = None
            dialog.deleteLater()
            if code == ConfirmDialog.Accepted:
                self._start_run(op_id, params, token, typed)
            else:
                self._set_running(op_id, False)
                self.result_view.show_result(op.title, Result(Status.OK, "Cancelled. Nothing was changed."))
        dialog.finished.connect(done)
        dialog.open()

    def _finished(self, op_id: str, result: Result, seconds: float) -> None:
        self._set_running(op_id, False)
        # Only show the result the user asked for most recently.
        if getattr(self, "_last_requested", op_id) == op_id:
            self.result_view.show_result(self.registry.get(op_id).title, result, seconds)
        self.prefs = self.prefs.add_recent(op_id)
        self.prefs_store.save(self.prefs)

    # -- Phase 2: favourites and list choices -------------------------------------

    def toggle_favourite(self, op_id: str) -> None:
        self.prefs = self.prefs.toggle_favourite(op_id)
        self.prefs_store.save(self.prefs)
        if op_id in self.cards:
            self.cards[op_id].set_favourite(op_id in self.prefs.favourites)
        current = self.sidebar.currentItem().text() if self.sidebar.currentItem() else _ALL
        if current == _FAVOURITES and not self.search.text().strip():
            self.refresh_cards()

    def load_choices(self, op_id: str) -> None:
        if op_id in self.loading_choices:
            return
        self.loading_choices.add(op_id)
        job = _OptionsJob(self.service, op_id)
        job.signals.options.connect(self._choices_loaded)
        self.pool.start(job)

    def _choices_loaded(self, op_id: str, choices: dict, message: str) -> None:
        self.loading_choices.discard(op_id)
        if op_id in self.cards:
            self.cards[op_id].set_choices(choices, message)

    def changes_running(self) -> list[str]:
        """Titles of operations that change something and have not finished."""
        return [self.registry.get(i).title for i in sorted(self.running)
                if self.registry.get(i).risk >= RiskLevel.LOW and i != self._previewing
                and not (self.confirm_dialog is not None and self.confirm_dialog.op.id == i)]

    def ask_to_close(self, titles: list[str]) -> bool:
        box = QMessageBox(QMessageBox.Icon.Warning, APP_TITLE,
                          f"“{titles[0]}” is still running." if len(titles) == 1 else
                          f"{len(titles)} changes are still running.", parent=self)
        box.setInformativeText("If you close the window, the change carries on in the background and the "
                               "app ends when it has finished. You will not see its result.")
        keep = box.addButton("Keep the Window Open", QMessageBox.ButtonRole.RejectRole)
        box.addButton("Close Anyway", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(keep)
        box.exec()
        return box.clickedButton() is not keep

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt name
        titles = self.changes_running()
        if titles and not self.ask_to_close(titles):
            event.ignore()
            return
        if self.self_test_dialog is not None and not self.self_test_dialog.is_finished:
            self.self_test_dialog.request_stop()
        self.gamepad.close()
        self.service.shutdown()
        super().closeEvent(event)
