"""The My Apps window: the home-made apps, whether each is installed, and an Open button.

Updating and building happen in a visible terminal, through the "Update Linux Command Center" and
"Build my apps" Terminal Commands; this window offers both, shows the apps and starts them. The list and the
launching are in lcc.core.my_apps.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from lcc.backends.exec import NoTerminal, find_terminal
from lcc.core import my_apps
from lcc.core import terminal_commands as tc
from lcc.ui.icons import first_icon

HOW_TO = ("Your own small apps, made for this computer. Open starts one.\n"
          "Update: downloads the newest version of everything (Command Center and these apps) and "
          "rebuilds the apps that changed. It opens a terminal and asks for your password. Use it after "
          "new changes are made.\n"
          "Build my apps: rebuilds from what is already on this computer, without downloading. Use it "
          "if a build failed. No password.\n"
          "Refresh: only checks again which apps are installed.\n"
          "The first build downloads KDE's build kit, about 1-2 GB, once.")


def update_in_terminal() -> str:
    """Run the "Update Linux Command Center" Terminal Command (which also builds the apps)."""
    return tc.run_in_terminal("update_app", {"folder": tc.folder_choices()[0]})


def build_in_terminal() -> str:
    """Run the "Build my apps" Terminal Command with the repository folder filled in."""
    return tc.run_in_terminal("build_apps", {"folder": tc.folder_choices()[0]})


class AppCard(QFrame):
    def __init__(self, app: my_apps.HomeApp, installed: bool | None, launch: Callable[[str], None],
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app, self._launch = app, launch
        self.setFrameShape(QFrame.StyledPanel)
        row = QHBoxLayout(self)
        self.icon = QLabel()
        self.icon.setPixmap(first_icon(app.icon).pixmap(48, 48))
        self.icon.setFixedSize(52, 52)
        row.addWidget(self.icon, 0, Qt.AlignTop)
        text = QVBoxLayout()
        text.addWidget(QLabel(f"<b>{app.name}</b>"))
        about = QLabel(app.description)
        about.setWordWrap(True)
        text.addWidget(about)
        self.status = QLabel()
        text.addWidget(self.status)
        row.addLayout(text, 1)
        self.open_button = QPushButton(first_icon(("media-playback-start", "system-run")), "Open")
        self.open_button.setAccessibleName(f"Open {app.name}")
        self.open_button.clicked.connect(self.open)
        row.addWidget(self.open_button, 0, Qt.AlignVCenter)
        self.set_installed(installed)

    def set_installed(self, installed: bool | None) -> None:
        self.open_button.setEnabled(bool(installed))
        if installed is None:
            self.status.setText("Could not ask Flatpak whether it is installed.")
        elif installed:
            self.status.setText("Installed.")
        else:
            self.status.setText("Not built yet: use Build my apps.")

    def open(self) -> None:
        try:
            self._launch(self.app.id)
            self.status.setText("Opening…")
        except Exception as exc:  # noqa: BLE001 - shown to the person, nothing else to do
            self.status.setText(f"Could not open it: {exc}")


class MyAppsDialog(QDialog):
    def __init__(self, parent: QWidget | None = None, *,
                 installed: Callable[[], set[str] | None] | None = None,
                 launch: Callable[[str], None] | None = None,
                 build: Callable[[], str] | None = None,
                 update: Callable[[], str] | None = None,
                 can_build: bool | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("My Apps")
        self.resize(620, 420)
        self._installed = installed or (lambda: my_apps.installed_ids())
        self._build = build or build_in_terminal
        self._update = update or update_in_terminal
        launch = launch or (lambda app_id: my_apps.launch(app_id))
        lay = QVBoxLayout(self)
        how = QLabel(HOW_TO)
        how.setWordWrap(True)
        lay.addWidget(how)

        actions = QHBoxLayout()
        has_terminal = find_terminal() is not None if can_build is None else can_build
        self.update_button = QPushButton(first_icon(("system-software-update", "view-refresh")), "Update")
        self.update_button.setToolTip("Download the newest version and rebuild the apps that changed")
        self.update_button.clicked.connect(self.update_all)
        self.update_button.setEnabled(has_terminal)
        self.build_button = QPushButton(first_icon(("run-build-install", "run-build")), "Build my apps")
        self.build_button.clicked.connect(self.build)
        self.build_button.setToolTip("Rebuild from what is already on this computer")
        self.build_button.setEnabled(has_terminal)
        self.refresh_button = QPushButton(first_icon(("view-refresh",)), "Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        self.message = QLabel()
        actions.addWidget(self.update_button)
        actions.addWidget(self.build_button)
        actions.addWidget(self.refresh_button)
        actions.addWidget(self.message, 1)
        lay.addLayout(actions)

        holder = QWidget()
        column = QVBoxLayout(holder)
        self.cards: dict[str, AppCard] = {}
        for app in my_apps.APPS:
            card = AppCard(app, None, launch)
            self.cards[app.id] = card
            column.addWidget(card)
        column.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(holder)
        lay.addWidget(scroll, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.refresh()

    def refresh(self) -> None:
        ids = self._installed()
        for app_id, card in self.cards.items():
            card.set_installed(None if ids is None else app_id in ids)

    def update_all(self) -> None:
        try:
            where = self._update()
            self.message.setText(f"Updating in {where}. When it is done, close and reopen Command Center, "
                                 "then press Refresh here.")
        except (NoTerminal, OSError) as exc:
            self.message.setText(f"Could not open a terminal ({exc}). "
                                 "Use Terminal Commands → Update Linux Command Center → Copy.")

    def build(self) -> None:
        try:
            where = self._build()
            self.message.setText(f"Building in {where}. Press Refresh when it says it is done.")
        except (NoTerminal, OSError) as exc:
            self.message.setText(f"Could not open a terminal ({exc}). Use Terminal Commands → Build my apps → Copy.")
