"""The Terminal Commands window: each command as a small form, with Run in Terminal and Copy.

Each field is an editable drop-down: pick a known choice, or type. Run and Copy work only when
every field is valid; the line under the fields shows the exact command that would run. The
building and checking of commands is in lcc.core.terminal_commands; this file only shows them.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from lcc.backends.exec import NoTerminal, find_terminal
from lcc.core import terminal_commands as tc
from lcc.ui.icons import first_icon
from lcc.ui.theme import fixed_font

HOW_TO = ("Run in Terminal opens a terminal window that shows the command and runs it; commands marked "
          "“may ask for your password” ask in that window or in the system's password dialog. Copy puts "
          "the command on the clipboard, to paste into a terminal yourself (Ctrl+Shift+V).")


class CommandCard(QFrame):
    def __init__(self, command: tc.TerminalCommand, run: Callable[[str, dict], str],
                 can_run: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.command, self._run = command, run
        self.setFrameShape(QFrame.StyledPanel)
        lay = QVBoxLayout(self)
        heading = command.title + (" · may ask for your password" if command.admin else "")
        top = QHBoxLayout()
        self.icon = QLabel()
        self.icon.setPixmap(first_icon(command.icon).pixmap(22, 22))
        self.icon.setFixedSize(24, 24)
        top.addWidget(self.icon)
        top.addWidget(QLabel(f"<b>{heading}</b>"), 1)
        lay.addLayout(top)
        explanation = QLabel(command.explanation)
        explanation.setWordWrap(True)
        lay.addWidget(explanation)
        self.inputs: dict[str, QComboBox] = {}
        if command.fields:
            form = QFormLayout()
            for f in command.fields:
                box = QComboBox()
                box.setEditable(True)
                box.setInsertPolicy(QComboBox.NoInsert)
                try:
                    choices = f.options()
                except Exception:  # noqa: BLE001 - no choices is fine: the field can still be typed
                    choices = []
                box.addItems(choices)
                box.setToolTip(f.help)
                box.setAccessibleName(f.label)
                box.lineEdit().setPlaceholderText(f.help or f.label)
                box.currentTextChanged.connect(self.update_preview)
                self.inputs[f.name] = box
                form.addRow(f.label, box)
            lay.addLayout(form)
        self.preview = QLineEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(fixed_font())
        self.preview.setAccessibleName(f"Command: {command.title}")
        self.problem = QLabel()
        self.problem.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(self.preview, 1)
        self.run_button = QPushButton(QIcon.fromTheme("utilities-terminal"), "Run in Terminal")
        self.run_button.setAccessibleName(f"Run in a terminal: {command.title}")
        self.run_button.clicked.connect(self.run)
        self.copy_button = QPushButton(QIcon.fromTheme("edit-copy"), "Copy")
        self.copy_button.setAccessibleName(f"Copy the command: {command.title}")
        self.copy_button.clicked.connect(self.copy)
        self.can_run = can_run
        if not can_run:
            self.run_button.setToolTip("No terminal app (Konsole or Ptyxis) was found; use Copy instead.")
        row.addWidget(self.run_button)
        row.addWidget(self.copy_button)
        lay.addLayout(row)
        lay.addWidget(self.problem)
        self.update_preview()

    def values(self) -> dict[str, str]:
        return {name: box.currentText() for name, box in self.inputs.items()}

    def rendered(self) -> str | None:
        try:
            return tc.render(self.command, self.values())
        except tc.CommandError as exc:
            self.problem.setText(str(exc))
            return None

    def update_preview(self, *_args) -> None:
        self.problem.setText("")
        text = self.rendered()
        self.preview.setText(text or "")
        self.preview.setCursorPosition(0)
        self.run_button.setEnabled(text is not None and self.can_run)
        self.copy_button.setEnabled(text is not None)

    def run(self) -> None:
        if self.rendered() is None:
            return
        try:
            used = self._run(self.command.id, self.values())
            self.problem.setText(f"Opened in {used}.")
        except (NoTerminal, OSError) as exc:
            self.problem.setText(f"Could not open a terminal ({exc}). Use Copy instead.")

    def copy(self) -> None:
        text = self.rendered()
        if text is None:
            return
        QGuiApplication.clipboard().setText(text)
        self.copy_button.setText("Copied")
        QTimer.singleShot(2000, self.copy_button, lambda: self.copy_button.setText("Copy"))


class TerminalCommandsDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, run: Callable[[str, dict], str] = tc.run_in_terminal,
                 can_run: bool | None = None, commands: tuple[tc.TerminalCommand, ...] = tc.COMMANDS) -> None:
        super().__init__(parent)
        self.setWindowTitle("Terminal Commands")
        self.resize(780, 560)
        can_run = find_terminal() is not None if can_run is None else can_run
        outer = QVBoxLayout(self)
        how = QLabel(HOW_TO)
        how.setWordWrap(True)
        outer.addWidget(how)
        body = QWidget()
        lay = QVBoxLayout(body)
        self.cards = [CommandCard(c, run, can_run) for c in commands]
        for card in self.cards:
            lay.addWidget(card)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        if self.cards:
            self.cards[0].run_button.setFocus(Qt.OtherFocusReason)
