"""Terminal Commands: ready-made commands to copy and paste into a terminal yourself.

The app never runs these. It only shows them and copies one to the clipboard when asked. They
use the normal, separately trusted tools (git, sudo and the repository's own installer), so
nothing here gives the app any new power. The update command uses the folder the app was
installed from, which packaging/install.sh records.
"""
from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from lcc.ui.theme import fixed_font

SOURCE_FOLDER_FILE = "/usr/local/lib/linux-command-center/source-folder"
DEFAULT_FOLDER = "~/Linux-cmnd-cntr"  # where `git clone` puts it, from the home folder
REPOSITORY = "https://github.com/jonkellyrice-cmyk/Linux-cmnd-cntr.git"

HOW_TO = ("The app never runs these. Press Copy, open a terminal (Konsole), paste with Ctrl+Shift+V "
          "and press Enter. Commands with sudo ask for your password in the terminal.")


@dataclass(frozen=True)
class TerminalCommand:
    title: str
    explanation: str
    command: str


def source_folder(path: str = SOURCE_FOLDER_FILE) -> str | None:
    """The folder the app was installed from, if the installer recorded a sensible one."""
    try:
        text = Path(path).read_text(encoding="utf-8")[:4097]
    except (OSError, ValueError):
        return None
    lines = text.splitlines()
    folder = lines[0] if len(lines) == 1 else ""
    if not folder.startswith("/") or len(folder) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in folder):
        return None
    return folder


def folder_argument(folder: str | None) -> str:
    """The folder, safe to paste: quoted, except the default, whose ~ must stay unquoted."""
    return shlex.quote(folder) if folder else DEFAULT_FOLDER


def terminal_commands(folder: str | None) -> list[TerminalCommand]:
    where = folder_argument(folder)
    note = "" if folder else (f" (This assumes the repository folder is {DEFAULT_FOLDER}; change it if yours "
                              "is somewhere else.)")
    return [
        TerminalCommand(
            "Update Linux Command Center",
            "Downloads the newest version into your repository folder and installs it. Close the app first, "
            "and open it again afterwards. Also use this if the app stops opening after a big system update."
            + note,
            f"cd {where} && git pull --ff-only && sudo ./packaging/install.sh"),
        TerminalCommand(
            "Open the app from the terminal",
            "Starts the app with its messages shown in the terminal. Useful if it will not open from the app "
            "menu: the terminal shows why.",
            "linux-command-center"),
        TerminalCommand(
            "Remove Linux Command Center",
            "Removes the app and its menu entry. Your settings and self-test reports are kept." + note,
            f"cd {where} && sudo ./packaging/uninstall.sh"),
        TerminalCommand(
            "Download the repository again",
            "Only if the repository folder is gone: downloads a fresh copy into your home folder. Then use "
            "“Update Linux Command Center”.",
            f"cd ~ && git clone {REPOSITORY}"),
    ]


class TerminalCommandsDialog(QDialog):
    def __init__(self, commands: list[TerminalCommand], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Terminal Commands")
        self.resize(760, 520)
        self.copy_buttons: list[QPushButton] = []
        outer = QVBoxLayout(self)
        how = QLabel(HOW_TO)
        how.setWordWrap(True)
        outer.addWidget(how)
        body = QWidget()
        lay = QVBoxLayout(body)
        for item in commands:
            frame = QFrame()
            frame.setFrameShape(QFrame.StyledPanel)
            fl = QVBoxLayout(frame)
            title = QLabel(f"<b>{item.title}</b>")
            explanation = QLabel(item.explanation)
            explanation.setWordWrap(True)
            row = QHBoxLayout()
            text = QLineEdit(item.command)
            text.setReadOnly(True)
            text.setFont(fixed_font())
            text.setCursorPosition(0)
            text.setAccessibleName(f"Command: {item.title}")
            copy = QPushButton(QIcon.fromTheme("edit-copy"), "Copy")
            copy.setAccessibleName(f"Copy the command: {item.title}")
            copy.clicked.connect(lambda _c=False, c=item.command, b=copy: self.copy(c, b))
            self.copy_buttons.append(copy)
            row.addWidget(text, 1)
            row.addWidget(copy)
            fl.addWidget(title)
            fl.addWidget(explanation)
            fl.addLayout(row)
            lay.addWidget(frame)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        if self.copy_buttons:
            self.copy_buttons[0].setFocus(Qt.OtherFocusReason)

    def copy(self, command: str, button: QPushButton) -> None:
        QGuiApplication.clipboard().setText(command)
        button.setText("Copied")
        QTimer.singleShot(2000, button, lambda: button.setText("Copy"))  # skipped if the dialog is gone
