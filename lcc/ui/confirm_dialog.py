"""Phase 3: the confirmation shown before a moderate operation runs.
(Phase 4 adds an "I understand" box for high risk; Phase 5 a typed phrase for destructive.)

It shows the preview (what would change), the consequences, whether it can be undone,
and that the system itself may ask for permission. Cancel has the focus, so pressing
Enter or the gamepad's confirm button straight away never changes anything.

The dialog decides nothing: accepting it only lets the window pass the preview's
confirmation token to OperationService, which checks it again.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from lcc.core.model import Result, RiskLevel
from lcc.core.registry import Operation
from lcc.ui.result_view import ResultView

PERMISSION_NOTE = ("Your system may ask for permission in its own window. Type your password only there: "
                   "this app never asks for it.")


class ConfirmDialog(QDialog):
    def __init__(self, op: Operation, preview: Result, parent=None, phrase: str | None = None) -> None:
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
        # Enter always means Cancel here, even on this button; it is pressed with Space or a click.
        self.confirm_button.setAccessibleDescription("Press Space to confirm. Enter cancels.")
        self.confirm_button.setToolTip("Press Space or click to confirm. Enter cancels.")
        self.confirm_button.setAutoDefault(False)
        self.confirm_button.clicked.connect(self.accept)
        self.cancel_button.setDefault(True)
        # Phase 4: a high-risk change also needs the person to tick that they understand.
        self.understand = None
        if op.risk >= RiskLevel.HIGH:
            self.understand = QCheckBox("I understand this changes a running part of the system")
            self.understand.setAccessibleName("I understand this changes a running part of the system")
            self.understand.toggled.connect(self._update_confirm)
            self.confirm_button.setEnabled(False)
        # Phase 5: a destructive operation also needs its exact phrase typed (from the preview).
        # The gamepad cannot type, so with a gamepad alone it can only be cancelled.
        self.phrase = phrase if op.risk >= RiskLevel.DESTRUCTIVE else None
        self.typed = None
        self.typed_label = None
        if op.risk >= RiskLevel.DESTRUCTIVE:
            self.typed_label = QLabel(f"This cannot be undone. To confirm, type exactly: {self.phrase or ''}")
            self.typed_label.setTextFormat(Qt.PlainText)
            self.typed_label.setWordWrap(True)
            self.typed = QLineEdit()
            self.typed.setAccessibleName("Type the confirmation text")
            self.typed.setAccessibleDescription(f"Type exactly: {self.phrase or ''}")
            self.typed_label.setBuddy(self.typed)
            self.typed.textChanged.connect(self._update_confirm)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.confirm_button)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(self.preview_view, 1)
        layout.addWidget(facts)
        if self.understand is not None:
            layout.addWidget(self.understand)
        if self.typed is not None:
            layout.addWidget(self.typed_label)
            layout.addWidget(self.typed)
        layout.addLayout(buttons)
        self.cancel_button.setFocus()

    def _update_confirm(self, *_args) -> None:
        ok = self.understand is None or self.understand.isChecked()
        if self.typed is not None:
            ok = ok and bool(self.phrase) and self.typed.text() == self.phrase
        self.confirm_button.setEnabled(ok)

    def typed_text(self) -> str | None:
        return self.typed.text() if self.typed is not None else None

    def buttons(self) -> list:
        """Gamepad stops in order: Cancel, the 'I understand' box (high risk), Confirm."""
        return [self.cancel_button] + ([self.understand] if self.understand is not None else []) \
            + [self.confirm_button]

    def showEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        self.cancel_button.setFocus()
