"""Main window: category sidebar, search, operation cards and the result pane."""
from __future__ import annotations

import sys
import time

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QMenu, QMessageBox, QPushButton, QScrollArea, QSplitter, QToolButton, QVBoxLayout,
                               QWidget)

from lcc.core.model import Result, RiskLevel, Status
from lcc.core.prefs import MemoryPrefsStore, PrefsStore
from lcc.core.registry import Category, Registry
from lcc.core.service import CONFIRM_AT, OperationRefused, OperationService
from lcc.ui.confirm_dialog import ConfirmDialog
from lcc.ui.gamepad import GamepadNavigator
from lcc.ui.my_apps import MyAppsDialog
from lcc.ui.terminal_commands import TerminalCommandsDialog
from lcc.ui.icons import CATEGORY_ICONS, SIDEBAR_ICONS, first_icon
from lcc.ui.operation_card import OperationCard
from lcc.ui.result_view import ResultView
from lcc.ui.theme import RISK_COLOURS, rgba

APP_TITLE = "Linux Command Center"
_ALL = "All operations"
_FAVOURITES = "Favourites"
_RECENT = "Recent"
_CATEGORY_ICONS = CATEGORY_ICONS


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


MAINTENANCE_OFF_NOTE = ("Maintenance is off. To use this, choose Maintenance with the Mode button at the top; "
                        "the app restarts in that mode.")
ADVANCED_OFF_NOTE = ("Advanced Mode is off. To use this, choose Advanced with the Mode button at the top; "
                     "the app restarts in that mode.")
# The modes, as the app's start-up switches (lcc.ui.app.session_ceiling). A mode is fixed for a
# session, so changing it starts the app again with the matching switch.
MODES = (
    (RiskLevel.READ_ONLY, "Read-only", (), "Only look at the computer. Nothing can be changed."),
    (RiskLevel.MODERATE, "Maintenance", ("--enable-maintenance",),
     "Also update, install and remove apps, and update or roll back the system. Each change is previewed "
     "first, and you confirm it; the system asks for your password."),
    (RiskLevel.HIGH, "Advanced", ("--advanced",),
     "Everything in Maintenance, and also start, stop and switch off services. Mistakes here can stop parts "
     "of the system working until the next restart. Each change is previewed and confirmed."),
)


def launch_detached(args: list[str]) -> bool:
    """Start this app again as its own process, with the same Python, and the given switches.
    -P and the root folder: Python must load the installed app, never an `lcc` folder that
    happens to be in the current folder."""
    from PySide6.QtCore import QProcess
    return QProcess.startDetached(sys.executable, ["-P", "-m", "lcc", *args], "/")[0]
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
        for name, icons in ([(n, SIDEBAR_ICONS[n]) for n in (_ALL, _FAVOURITES, _RECENT)]
                            + [(c.value, (_CATEGORY_ICONS[c],)) for c in Category]):
            item = QListWidgetItem(first_icon(icons), name)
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
        self.compact_toggle = QCheckBox("Compact list")
        self.compact_toggle.setChecked(True)
        self.compact_toggle.setToolTip("One line per operation; point at one to see what it does. "
                                       "Turn off to show every description.")
        self.compact_toggle.setAccessibleName("Compact list")
        self.compact_toggle.toggled.connect(self._set_compact)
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
        # Ready-made commands (updating the app, for one), run in a visible terminal or copied.
        self.commands_button = QPushButton("Terminal Commands")
        self.commands_button.setIcon(QIcon.fromTheme("utilities-terminal"))
        self.commands_button.setToolTip("Ready-made commands, such as updating this app: run one in a "
                                        "terminal window with one click, or copy it.")
        self.commands_button.setAccessibleName("Terminal commands")
        self.commands_button.clicked.connect(self.open_terminal_commands)
        self.apps_button = QPushButton("My Apps")
        self.apps_button.setIcon(QIcon.fromTheme("applications-all", QIcon.fromTheme("start-here-kde")))
        self.apps_button.setToolTip("Your own small apps, such as Desk Clock: open them, or build them.")
        self.apps_button.setAccessibleName("My apps")
        self.apps_button.clicked.connect(self.open_my_apps)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=self.open_self_test)
        self.self_test_dialog = None
        # The mode, and changing it without a terminal: the app restarts in the chosen mode.
        self.launch = launch_detached  # tests replace it
        current_mode = next(name for risk, name, _a, _d in MODES if risk == service.max_risk) \
            if service.max_risk in (m[0] for m in MODES) else "Read-only"
        self.mode_button = QToolButton()
        self.mode_button.setText(f"Mode: {current_mode}")
        self.mode_button.setIcon(QIcon.fromTheme("security-medium" if service.max_risk else "security-high"))
        self.mode_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.mode_button.setPopupMode(QToolButton.InstantPopup)
        self.mode_button.setAccessibleName(f"Mode: {current_mode}. Change mode")
        self.mode_button.setToolTip("What this app may do. Changing it restarts the app.")
        mode_menu = QMenu(self.mode_button)
        for risk, name, args, description in MODES:
            action = mode_menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(risk == service.max_risk)
            action.setToolTip(description)
            action.triggered.connect(lambda _c=False, r=risk: self.change_mode(r))
        mode_menu.setToolTipsVisible(True)
        self.mode_button.setMenu(mode_menu)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.mode_button)
        top.addWidget(self.apps_button)
        top.addWidget(self.commands_button)
        top.addWidget(self.self_test_button)
        mlay.addLayout(top)
        heading_row = QHBoxLayout()
        heading_row.addWidget(self.heading, 1)
        heading_row.addWidget(self.compact_toggle)
        mlay.addLayout(heading_row)
        mlay.addWidget(card_scroll, 1)

        self.result_view = ResultView()
        right = QSplitter(Qt.Vertical)
        right.addWidget(middle)
        right.addWidget(self.result_view)
        right.setStretchFactor(0, 1)
        right.setStretchFactor(1, 1)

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
                w.hide()  # headings and notes: hidden at once, deleted when Qt next gets round to it
                w.deleteLater()
        ops = self.visible_operations()
        text = self.search.text().strip()
        current = self.sidebar.currentItem().text() if self.sidebar.currentItem() else _ALL
        self.heading.setText(f"<b>{len(ops)} result(s) for “{text}”</b>" if text else f"<b>{current}</b>")
        grouped = not text and current == _ALL
        last_category = None
        for op in ops:
            if grouped and op.category is not last_category:  # a heading per category in the long list
                last_category = op.category
                header = QLabel(f"<b>{op.category.value}</b>")
                header.setContentsMargins(2, 8, 0, 0)
                self.card_layout.addWidget(header)
            card = self.cards.get(op.id)
            if card is None:
                card = OperationCard(op, compact=self.compact_toggle.isChecked())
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

    def open_terminal_commands(self) -> TerminalCommandsDialog:
        dialog = TerminalCommandsDialog(self)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.open()
        return dialog

    def open_my_apps(self) -> MyAppsDialog:
        dialog = MyAppsDialog(self)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.open()
        return dialog

    def change_mode(self, risk: RiskLevel) -> bool:
        """Ask, then start the app again in the chosen mode and close this window."""
        if risk == self.service.max_risk:
            return False
        risk_, name, args, description = next(m for m in MODES if m[0] == risk)
        if self.changes_running():
            QMessageBox.information(self, "A change is still running",
                                    "Wait until the change has finished, then change the mode.")
            return False
        if not self.confirm_mode(risk, name, description):
            return False
        if not self.launch(list(args)):
            QMessageBox.warning(self, "Could not restart", "The app could not be started again. "
                                "Open it from the app menu; it starts in read-only mode.")
            return False
        self.close()
        return True

    def confirm_mode(self, risk: RiskLevel, name: str, description: str) -> bool:
        box = QMessageBox(QMessageBox.Warning if risk >= RiskLevel.HIGH else QMessageBox.Question,
                          f"Restart in {name} mode?", f"{description}\n\nThe app closes and opens again in "
                          f"{name} mode. Results shown now are not kept.", parent=self)
        go = box.addButton(f"Restart in {name} Mode", QMessageBox.AcceptRole)
        stay = box.addButton("Cancel", QMessageBox.RejectRole)
        box.setDefaultButton(stay)  # Cancel is the default: Enter or the gamepad's A never switches by accident
        box.exec()
        return box.clickedButton() is go

    def _set_compact(self, on: bool) -> None:
        for card in self.cards.values():
            card.set_compact(on)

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
