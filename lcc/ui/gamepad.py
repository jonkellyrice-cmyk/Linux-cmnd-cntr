"""Gamepad navigation for the main window: Qt timer for the driver, focus gating, commands.

The driver only polls while the window, its confirmation dialog or its Self-Test window
is in front and no other dialog or popup is open. Commands move focus, change category
or search, change a list's value, toggle a favourite, or press the focused button;
everything a button press runs still goes through OperationService.
"""
from __future__ import annotations

import sys

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QSpinBox

from lcc.input.controls import legend_text
from lcc.input.driver import ControllerDriver


class QtScheduler(QObject):
    """GLib-style timeout_add/source_remove on top of QTimer, for ControllerDriver."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._timers: dict[int, QTimer] = {}
        self._next = 1

    def timeout_add(self, ms: int, fn) -> int:
        source, self._next = self._next, self._next + 1
        timer = QTimer(self)
        timer.setInterval(ms)

        def tick() -> None:
            if fn() is False:
                self.source_remove(source)

        timer.timeout.connect(tick)
        self._timers[source] = timer
        timer.start()
        return source

    def source_remove(self, source: int) -> None:
        timer = self._timers.pop(source, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()


class GamepadNavigator(QObject):
    """Connects a ControllerDriver to MainWindow. `start()` loads SDL; tests may pass a backend."""

    def __init__(self, window) -> None:
        super().__init__(window)
        self.window = window
        self.driver: ControllerDriver | None = None
        self.scheduler = QtScheduler(self)
        self.closed = False
        self.legend = QLabel()
        self.legend.setVisible(False)
        self.legend.setAccessibleName("Gamepad controls")
        window.statusBar().addPermanentWidget(self.legend)
        self._sync_pending = False

    # -- lifecycle -------------------------------------------------------------

    def start(self, backend=None) -> bool:
        if self.closed or self.driver is not None:
            return False
        if backend is None:
            try:
                from lcc.input.sdl import SDLGamepad
                backend = SDLGamepad()
            except Exception as error:  # noqa: BLE001 - no SDL3 or no gamepad subsystem
                print(f"Warning: gamepad support disabled: {error}", file=sys.stderr)
                return False
        self.driver = ControllerDriver(backend, self.context, self.dispatch, self.scheduler, active=False)
        app = QApplication.instance()
        app.applicationStateChanged.connect(self.context_changed)
        app.focusWindowChanged.connect(self.context_changed)
        self.sync()
        return True

    def close(self) -> None:
        self.closed = True
        if self.driver is not None:
            self.driver.close()
            self.driver = None

    def context(self):
        """'main' while the window may take gamepad input, 'confirm' while the window's own
        confirmation dialog is open (Phase 3), 'selftest' while the Self-Test window is in
        front, otherwise None."""
        w = self.window
        if self.closed or not w.isVisible():
            return None
        for name, attr in (("confirm", "confirm_dialog"), ("selftest", "self_test_dialog")):
            dialog = getattr(w, attr, None)
            if dialog is not None and dialog.isVisible() and QApplication.activePopupWidget() is None \
                    and (QApplication.activeModalWidget() is dialog or QApplication.activeWindow() is dialog):
                return name
        if not w.isActiveWindow():
            return None
        if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
            return None
        return "main"

    def context_changed(self, *_args) -> None:
        if self.closed or self.driver is None:
            return
        self.driver.reset_inputs()
        if not self._sync_pending:  # coalesce bursts of focus notifications
            self._sync_pending = True
            QTimer.singleShot(0, self.sync)

    def sync(self) -> None:
        self._sync_pending = False
        if not self.closed and self.driver is not None:
            self.driver.set_active(self.context() is not None)

    # -- commands --------------------------------------------------------------

    def targets(self) -> list:
        """Focusable stops, top to bottom: each card's choice pickers, then its Run button.
        Above them: the search box, and above that the Self-Test button."""
        out = []
        for card in self.window.visible_cards():
            out += [w for w in getattr(card, "param_widgets", {}).values() if w.isEnabled()]
            if card.button.isEnabled():
                out.append(card.button)
        return out

    @staticmethod
    def card_of(widget):
        while widget is not None and not hasattr(widget, "op"):
            widget = widget.parentWidget()
        return widget

    def focus_target(self, button) -> None:
        if not button.isVisible():
            # Cards re-added after a category or search change are shown on the next
            # event-loop turn (Qt queues the show); focus them once they are visible.
            QTimer.singleShot(0, lambda: self.focus_target(button) if button.isVisible() else None)
            return
        button.setFocus()
        card = self.card_of(button)
        if card is not None:  # the Self-Test button sits above the list, always in view
            self.window.card_scroll.ensureWidgetVisible(card)

    def dispatch(self, command: str) -> None:
        w = self.window
        labels = self.driver.backend.button_labels if self.driver is not None else None
        self.legend.setText(legend_text(labels))
        self.legend.setVisible(True)
        focused = QApplication.focusWidget()
        if self.context() == "confirm":
            self.dispatch_confirm(command, focused)
            return
        if self.context() == "selftest":
            self.dispatch_buttons(w.self_test_dialog, command, focused)
            return
        targets = self.targets()
        if command == "focus_search":
            w.search.setFocus()
            w.search.selectAll()
        elif command == "back":
            if w.search.text():
                w.search.clear()
                if targets := self.targets():
                    self.focus_target(targets[0])
            else:
                w.sidebar.setFocus()
        elif command in ("previous_tab", "next_tab"):
            if w.search.text():
                w.search.clear()
            count = w.sidebar.count()
            step = 1 if command == "next_tab" else -1
            w.sidebar.setCurrentRow((w.sidebar.currentRow() + step) % count)
            if targets := self.targets():
                self.focus_target(targets[0])
        elif command == "confirm" and focused is getattr(w, "self_test_button", None):
            focused.click()
        elif command == "confirm":
            if focused in targets and hasattr(focused, "click"):
                focused.click()
            elif focused in targets:  # a choice picker: confirm moves on to the card's Run button
                card = self.card_of(focused)
                if card is not None and card.button.isEnabled():
                    self.focus_target(card.button)
            elif targets:
                self.focus_target(targets[0])
        elif command in ("left", "right"):
            step = -1 if command == "left" else 1
            if isinstance(focused, QComboBox) and focused.count():
                focused.setCurrentIndex(max(0, min(focused.count() - 1, focused.currentIndex() + step)))
            elif isinstance(focused, QSpinBox):
                focused.stepBy(step)
        elif command == "toggle_favourite":
            card = self.card_of(focused)
            if card is not None and focused in targets:
                card.star.toggle()
        elif command == "up" and focused is w.search and getattr(w, "self_test_button", None) is not None:
            w.self_test_button.setFocus()
        elif command in ("up", "down") and focused is getattr(w, "self_test_button", None):
            if command == "down":
                w.search.setFocus()
        elif command in ("up", "down"):
            if not targets:
                return
            index = targets.index(focused) if focused in targets else None
            if command == "down":
                self.focus_target(targets[0 if index is None else min(index + 1, len(targets) - 1)])
            elif index is None:
                if focused is not w.search:
                    self.focus_target(targets[0])
            elif index == 0:
                w.search.setFocus()
            else:
                self.focus_target(targets[index - 1])

    def dispatch_confirm(self, command: str, focused) -> None:
        """Phase 3: in the confirmation dialog, move between Cancel and Confirm, press the
        focused one, or cancel with Back. Nothing here confirms without a deliberate press."""
        self.dispatch_buttons(self.window.confirm_dialog, command, focused)

    @staticmethod
    def dispatch_buttons(dialog, command: str, focused) -> None:
        """In a dialog: move between its buttons, press the focused one, or close it with Back."""
        buttons = dialog.buttons()
        if command == "back":
            dialog.reject()
        elif command == "confirm":
            if focused in buttons and focused.isEnabled():
                focused.click()
            else:
                enabled = [b for b in buttons if b.isEnabled()]
                if enabled:
                    enabled[0].setFocus()
        elif command in ("left", "right", "up", "down"):
            stops = [b for b in buttons if b.isEnabled()]
            index = stops.index(focused) if focused in stops else 0
            step = -1 if command in ("left", "up") else 1
            stops[max(0, min(len(stops) - 1, index + step))].setFocus()
