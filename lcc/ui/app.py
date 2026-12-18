"""Builds the application: context, registry, service, window."""
from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from lcc import __version__
from lcc.core.prefs import PrefsStore
from lcc.core.service import OperationService
from lcc.operations import build_registry
from lcc.platform.detect import Context
from lcc.ui.main_window import APP_TITLE, MainWindow

APP_ID = "io.github.jonkellyrice.LinuxCommandCenter"


def main(argv: list[str] | None = None) -> int:
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_TITLE)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(QIcon.fromTheme("utilities-system-monitor"))
    ctx = Context.default()
    registry = build_registry()
    service = OperationService(registry, ctx)
    window = MainWindow(registry, service, subtitle=f"{ctx.platform.description} · version {__version__} · "
                                                    "read-only mode", prefs_store=PrefsStore())
    window.show()
    QTimer.singleShot(0, window.gamepad.start)
    return app.exec()
