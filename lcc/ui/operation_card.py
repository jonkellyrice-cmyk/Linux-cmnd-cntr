"""A card describing one operation, with its icon, safety badge and a Run button.

Compact (the default): one line per operation, the description in the tooltip. Detailed: the
description and what it touches are shown too.
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSpinBox,
                               QToolButton, QVBoxLayout)

from lcc.core.params import Choice, IntRange
from lcc.core.registry import Operation
from lcc.ui.icons import operation_icon
from lcc.ui.theme import RISK_COLOURS, badge_style


class OperationCard(QFrame):
    run_requested = Signal(str)
    favourite_toggled = Signal(str)

    def __init__(self, op: Operation, parent=None, compact: bool = True) -> None:
        super().__init__(parent)
        self.op = op
        self._choices_read_at: float | None = None
        self.setFrameShape(QFrame.StyledPanel)
        self.setObjectName("operationCard")
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.setAccessibleName(op.title)
        self.setAccessibleDescription(op.summary)

        self.icon = QLabel()
        self.icon.setPixmap(operation_icon(op.id, op.category).pixmap(22, 22))
        self.icon.setFixedSize(24, 24)
        self.icon.setAccessibleName("")
        title = QLabel(f"<b>{op.title}</b>")
        title.setTextFormat(Qt.RichText)
        self.summary = summary = QLabel(op.summary)
        summary.setWordWrap(True)
        summary.setTextInteractionFlags(Qt.TextSelectableByMouse)

        badge = QLabel(op.risk.label)
        badge.setStyleSheet(badge_style(RISK_COLOURS[op.risk]))
        badge.setToolTip("This operation only looks at your computer; it changes nothing."
                         if int(op.risk) == 0 else
                         f"{op.risk.label}: {op.reversible.value}. You see a preview and confirm first."
                         if int(op.risk) >= 2 else f"{op.risk.label}: {op.reversible.value}.")
        self.effects = effects = QLabel(" · ".join(e.value for e in op.effects))
        effects.setStyleSheet("color: palette(placeholder-text);")
        effects.setWordWrap(True)

        self.button = QPushButton("Run")
        self.button.setDefault(False)
        self.button.setAccessibleName(f"Run {op.title}")
        self.button.setToolTip(f"Run “{op.title}”")
        self.button.clicked.connect(lambda: self.run_requested.emit(op.id))

        self.star = QToolButton()
        self.star.setCheckable(True)
        self.star.setAutoRaise(True)
        self.star.setAccessibleName(f"Favourite: {op.title}")
        self.star.toggled.connect(self._star_toggled)
        self._paint_star(False)

        # Phase 2: one picker per parameter. Lists read at run time start empty and are
        # filled by set_choices(); the Run button stays off until every value is chosen.
        self.running = False
        self.allowed = True  # Phase 3: False when the operation is above the session's risk ceiling
        self.param_widgets: dict[str, QComboBox | QSpinBox] = {}
        params_row = QHBoxLayout()
        for p in op.params.params:
            if isinstance(p, IntRange):
                w = QSpinBox()
                w.setRange(p.minimum, p.maximum)
            else:
                w = QComboBox()
                w.setMinimumContentsLength(12)  # room to shrink in a narrow window; grows when there is space
                w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                if isinstance(p, Choice):
                    for value in p.choices:
                        w.addItem(value, value)
                else:
                    w.setPlaceholderText("Loading list…")
                    w.setEnabled(False)
                w.currentIndexChanged.connect(lambda _i: self._update_button())
            w.setAccessibleName(f"{p.label} for {op.title}")
            w.setToolTip(p.label)
            self.param_widgets[p.name] = w
            label = QLabel(p.label + ":")
            label.setBuddy(w)
            params_row.addWidget(label)
            params_row.addWidget(w, 1)
        self.choices_note = QLabel()
        self.choices_note.setWordWrap(True)
        self.choices_note.setVisible(False)

        self.top = top = QHBoxLayout()
        top.addWidget(self.icon)
        top.addWidget(title)
        top.addWidget(badge)
        top.addStretch(1)
        top.addWidget(self.star)

        self.bottom = bottom = QHBoxLayout()
        bottom.addWidget(effects, 1)
        bottom.addWidget(self.button)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(summary)
        if self.param_widgets:
            layout.addLayout(params_row)
            layout.addWidget(self.choices_note)
        self.allowed_note = QLabel()
        self.allowed_note.setWordWrap(True)
        self.allowed_note.setVisible(False)
        layout.addWidget(self.allowed_note)
        layout.addLayout(bottom)
        if int(op.risk) >= 2:
            self.button.setText("Preview…")
        self.compact = not compact
        self.set_compact(compact)
        self._update_button()

    def set_compact(self, compact: bool) -> None:
        """One line (icon, name, safety, star, button), or the description and effects as well."""
        if compact == self.compact:
            return
        self.compact = compact
        self.summary.setVisible(not compact)
        self.effects.setVisible(not compact)
        if compact:
            self.top.addWidget(self.button)  # moves it out of the bottom row
        else:
            self.bottom.addWidget(self.button)
        self.setToolTip(self.op.summary if compact else "")
        margin = 4 if compact else 9
        self.layout().setContentsMargins(9, margin, 9, margin)

    def set_running(self, running: bool) -> None:
        self.running = running
        self.button.setText("Running…" if running else "Preview…" if int(self.op.risk) >= 2 else "Run")
        self._update_button()

    def set_allowed(self, allowed: bool, note: str = "") -> None:
        self.allowed = allowed
        self.allowed_note.setText("" if allowed else note)
        self.allowed_note.setVisible(not allowed)
        self._update_button()

    # -- Phase 2: parameters and favourites --------------------------------------

    RETRY_S = 60.0  # a list that could not be read is read again at most this often

    def needs_choices(self) -> bool:
        if self._choices_read_at is not None and time.monotonic() - self._choices_read_at < self.RETRY_S:
            return False
        return any(isinstance(w, QComboBox) and not w.isEnabled() for w in self.param_widgets.values())

    def set_choices(self, choices: dict, message: str = "") -> None:
        self._choices_read_at = time.monotonic()
        for name, w in self.param_widgets.items():
            if not isinstance(w, QComboBox) or (name not in choices and w.isEnabled()):
                continue
            items = choices.get(name, [])
            w.clear()
            for value, label in items:
                w.addItem(label, value)
            w.setEnabled(bool(items))
            w.setPlaceholderText("Nothing to choose from" if not items else "")
        empty = any(isinstance(w, QComboBox) and w.count() == 0 for w in self.param_widgets.values())
        note = (f"Could not read the list: {message}" if message
                else "There is nothing to choose from on this computer." if empty else "")
        self.choices_note.setText(note)
        self.choices_note.setVisible(bool(note))
        self._update_button()

    def values(self) -> dict:
        out = {}
        for name, w in self.param_widgets.items():
            out[name] = w.value() if isinstance(w, QSpinBox) else w.currentData()
        return out

    def ready(self) -> bool:
        return all(v is not None for v in self.values().values())

    def _update_button(self) -> None:
        self.button.setEnabled(self.allowed and not self.running and self.ready())

    def set_favourite(self, on: bool) -> None:
        self.star.blockSignals(True)
        self.star.setChecked(on)
        self.star.blockSignals(False)
        self._paint_star(on)

    def _star_toggled(self, on: bool) -> None:
        self._paint_star(on)
        self.favourite_toggled.emit(self.op.id)

    def _paint_star(self, on: bool) -> None:
        self.star.setText("★" if on else "☆")
        self.star.setToolTip("Remove from favourites" if on else "Add to favourites")
        self.star.setAccessibleDescription("In favourites" if on else "Not in favourites")
