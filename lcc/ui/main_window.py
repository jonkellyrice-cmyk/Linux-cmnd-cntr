"""Main window: category sidebar, search, operation cards and the result pane."""
from __future__ import annotations

import time

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QScrollArea,
                               QSplitter, QVBoxLayout, QWidget)

from lcc.core.model import Result, Status
from lcc.core.registry import Category, Registry
from lcc.core.service import OperationRefused, OperationService
from lcc.ui.gamepad import GamepadNavigator
from lcc.ui.operation_card import OperationCard
from lcc.ui.result_view import ResultView

APP_TITLE = "Linux Command Center"
_ALL = "All operations"
_CATEGORY_ICONS = {
    Category.STORAGE: "drive-harddisk", Category.HARDWARE: "computer", Category.GRAPHICS: "video-display",
    Category.PROCESSES: "utilities-system-monitor", Category.NETWORK: "network-wired",
    Category.SOFTWARE: "system-software-install", Category.SYSTEM: "preferences-system",
}


class _Signals(QObject):
    finished = Signal(str, object, float)


class _Job(QRunnable):
    """Runs one operation through the service on a worker thread."""

    def __init__(self, service: OperationService, op_id: str) -> None:
        super().__init__()
        self.service, self.op_id = service, op_id
        self.signals = _Signals()

    def run(self) -> None:
        start = time.monotonic()
        try:
            result, _receipt = self.service.run(self.op_id)
        except OperationRefused as exc:
            result = Result(Status.FAILED, f"Not allowed: {exc}")
        except Exception as exc:  # noqa: BLE001 - never crash the UI
            result = Result(Status.FAILED, "Something went wrong.", technical=f"{type(exc).__name__}: {exc}")
        self.signals.finished.emit(self.op_id, result, time.monotonic() - start)


class MainWindow(QMainWindow):
    def __init__(self, registry: Registry, service: OperationService, subtitle: str = "") -> None:
        super().__init__()
        self.registry, self.service = registry, service
        self.cards: dict[str, OperationCard] = {}
        self.running: set[str] = set()
        self.pool = QThreadPool(self)
        self.setWindowTitle(APP_TITLE)
        self.resize(1200, 820)

        # Sidebar
        self.sidebar = QListWidget()
        self.sidebar.setAccessibleName("Categories")
        self.sidebar.setMaximumWidth(230)
        from PySide6.QtGui import QIcon
        for name, icon in [(_ALL, "view-list-details")] + [(c.value, _CATEGORY_ICONS[c]) for c in Category]:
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
        mlay.addWidget(self.search)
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

    # -- catalogue ------------------------------------------------------------

    def visible_operations(self):
        text = self.search.text().strip()
        current = self.sidebar.currentItem().text() if self.sidebar.currentItem() else _ALL
        ops = self.registry.search(text)
        if not text and current != _ALL:  # searching always looks everywhere
            ops = [op for op in ops if op.category.value == current]
        return ops

    def refresh_cards(self) -> None:
        while self.card_layout.count():
            w = self.card_layout.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
        ops = self.visible_operations()
        text = self.search.text().strip()
        current = self.sidebar.currentItem().text() if self.sidebar.currentItem() else _ALL
        self.heading.setText(f"<b>{len(ops)} result(s) for “{text}”</b>" if text else f"<b>{current}</b>")
        for op in ops:
            card = self.cards.get(op.id)
            if card is None:
                card = OperationCard(op)
                card.run_requested.connect(self.run_operation)
                self.cards[op.id] = card
            card.set_running(op.id in self.running)
            self.card_layout.addWidget(card)
        if not ops:
            self.card_layout.addWidget(QLabel("No operations match. Try a different word."))

    def visible_cards(self) -> list[OperationCard]:
        items = (self.card_layout.itemAt(i).widget() for i in range(self.card_layout.count()))
        return [w for w in items if isinstance(w, OperationCard)]

    # -- running --------------------------------------------------------------

    def run_operation(self, op_id: str) -> None:
        if op_id in self.running:
            return
        op = self.registry.get(op_id)
        self.running.add(op_id)
        self.cards[op_id].set_running(True)
        self.result_view.show_running(op.title)
        job = _Job(self.service, op_id)
        job.signals.finished.connect(self._finished)
        self._last_requested = op_id
        self.pool.start(job)

    def _finished(self, op_id: str, result: Result, seconds: float) -> None:
        self.running.discard(op_id)
        if op_id in self.cards:
            self.cards[op_id].set_running(False)
        # Only show the result the user asked for most recently.
        if getattr(self, "_last_requested", op_id) == op_id:
            self.result_view.show_result(self.registry.get(op_id).title, result, seconds)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt name
        self.gamepad.close()
        self.service.shutdown()
        super().closeEvent(event)
