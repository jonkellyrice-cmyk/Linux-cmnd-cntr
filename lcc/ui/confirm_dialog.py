"""Phase 3: the confirmation shown before a moderate operation runs.

It shows the preview (what would change), the consequences, whether it can be undone,
and that the system itself may ask for permission. Cancel has the focus, so pressing
Enter or the gamepad's confirm button straight away never changes anything.

The dialog decides nothing: accepting it only lets the window pass the preview's
confirmation token to OperationService, which checks it again.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from lcc.core.model import Result
from lcc.core.registry import Operation
from lcc.ui.result_view import ResultView

PERMISSION_NOTE = ("Your system may ask for permission in its own window. Type your password only there: "
                   "this app never asks for it.")


class ConfirmDialog(QDialog):
    def __init__(self, op: Operation, preview: Result, parent=None) -> None:
        super().__init__(parent)
        self.op = op
        self.setWindowTitle(f"Confirm: {op.title}")
        self.setModal(True)
        self.setAccessibleName(f"Confirm {op.title}")
        self.resize(640, 560)

        heading = QLabel(f"<b>{op.title}</b> — {op.risk.label}")
        heading.setTextFormat(Qt.RichText)
        self.preview_view = ResultView()
        self.preview_view.show_result("Preview", preview)
        facts = QLabel("<br>".join([
            "<b>What it changes:</b> " + "; ".join(e.value for e in op.effects),
            "<b>Can it be undone:</b> " + op.reversible.value + (f". {op.undo_hint}" if op.undo_hint else ""),
            "<b>Permission:</b> " + PERMISSION_NOTE,
        ]))
        facts.setTextFormat(Qt.RichText)
        facts.setWordWrap(True)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setAccessibleName("Cancel, change nothing")
        self.cancel_button.clicked.connect(self.reject)
        self.confirm_button = QPushButton(f"Yes, {op.title.lower()}")
        self.confirm_button.setAccessibleName(f"Confirm {op.title}")
        self.confirm_button.setAutoDefault(False)
        self.confirm_button.clicked.connect(self.accept)
        self.cancel_button.setDefault(True)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.confirm_button)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.preview_view, 1)
        layout.addWidget(facts)
        layout.addLayout(buttons)
        self.cancel_button.setFocus()

    def buttons(self) -> list[QPushButton]:
        return [self.cancel_button, self.confirm_button]

    def showEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        self.cancel_button.setFocus()
