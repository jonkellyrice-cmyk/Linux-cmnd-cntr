"""A card describing one operation, with its safety badge and a Run button."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout

from lcc.core.registry import Operation
from lcc.ui.theme import RISK_COLOURS, badge_style


class OperationCard(QFrame):
    run_requested = Signal(str)

    def __init__(self, op: Operation, parent=None) -> None:
        super().__init__(parent)
        self.op = op
        self.setFrameShape(QFrame.StyledPanel)
        self.setObjectName("operationCard")
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.setAccessibleName(op.title)
        self.setAccessibleDescription(op.summary)

        title = QLabel(f"<b>{op.title}</b>")
        title.setTextFormat(Qt.RichText)
        summary = QLabel(op.summary)
        summary.setWordWrap(True)
        summary.setTextInteractionFlags(Qt.TextSelectableByMouse)

        badge = QLabel(op.risk.label)
        badge.setStyleSheet(badge_style(RISK_COLOURS[op.risk]))
        badge.setToolTip("This operation only looks at your computer; it changes nothing."
                         if int(op.risk) == 0 else op.risk.label)
        effects = QLabel(" · ".join(e.value for e in op.effects))
        effects.setStyleSheet("color: palette(placeholder-text);")
        effects.setWordWrap(True)

        self.button = QPushButton("Run")
        self.button.setDefault(False)
        self.button.setAccessibleName(f"Run {op.title}")
        self.button.setToolTip(f"Run “{op.title}”")
        self.button.clicked.connect(lambda: self.run_requested.emit(op.id))

        bottom = QHBoxLayout()
        bottom.addWidget(badge)
        bottom.addWidget(effects, 1)
        bottom.addWidget(self.button)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(summary)
        layout.addLayout(bottom)

    def set_running(self, running: bool) -> None:
        self.button.setEnabled(not running)
        self.button.setText("Running…" if running else "Run")
