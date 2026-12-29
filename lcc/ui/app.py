"""Builds the application: context, registry, service, window."""
from __future__ import annotations

import argparse
import os
import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from lcc import __version__
from lcc.core.model import RiskLevel
from lcc.core.prefs import PrefsStore
from lcc.core.service import OperationService
from lcc.operations import build_registry
from lcc.platform.detect import Context
from lcc.ui.desktop_look import apply_desktop_look
from lcc.ui.main_window import APP_TITLE, MainWindow

APP_ID = "io.github.jonkellyrice.LinuxCommandCenter"


def parse_args(argv: list[str]) -> tuple[argparse.Namespace, list[str]]:
    """Our own options; everything else is left for Qt."""
    parser = argparse.ArgumentParser(prog="linux-command-center", add_help=True)
    parser.add_argument("--enable-maintenance", action="store_true",
                        help="allow low and moderate maintenance (app installs and updates, system update "
                             "and rollback) for this session; every change is previewed and confirmed first")
    parser.add_argument("--advanced", action="store_true",
                        help="Advanced Mode: also allow high-risk administration (starting, stopping and "
                             "changing system services) for this session; includes maintenance")
    parser.add_argument("--self-test", action="store_true",
                        help="run the read-only self-test without a window, print the report and save it")
    return parser.parse_known_args(argv)


def session_ceiling(args: argparse.Namespace) -> RiskLevel:
    """Phase 3: read-only unless maintenance was asked for when the app was started.
    Phase 4: HIGH only in Advanced Mode. Never above the build ceiling; the service refuses that anyway."""
    if args.advanced:
        return RiskLevel.HIGH
    return RiskLevel.MODERATE if args.enable_maintenance else RiskLevel.READ_ONLY


def main(argv: list[str] | None = None) -> int:
    argv = list(argv if argv is not None else sys.argv)
    args, qt_argv = parse_args(argv[1:])
    if args.self_test:  # Phase 7: no window, read-only
        from lcc.selftest.cli import main as self_test
        return self_test()
    app = QApplication(argv[:1] + qt_argv)
    app.setApplicationName(APP_TITLE)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName(APP_ID)
    try:  # cosmetic only: a problem here must never stop the app
        look = apply_desktop_look(app)
    except Exception as exc:  # noqa: BLE001
        look = f"Desktop look: could not follow the Plasma theme ({exc}); Qt's default look is kept."
    if os.environ.get("LCC_DEBUG_LOOK"):
        print(look, file=sys.stderr)
    app.setWindowIcon(QIcon.fromTheme("utilities-system-monitor"))
    ctx = Context.default()
    registry = build_registry()
    ceiling = session_ceiling(args)
    service = OperationService(registry, ctx, max_risk=ceiling)
    mode = {RiskLevel.HIGH: "Advanced Mode (changes are previewed and confirmed)",
            RiskLevel.MODERATE: "maintenance on (changes are previewed and confirmed)"}.get(ceiling, "read-only mode")
    window = MainWindow(registry, service, subtitle=f"{ctx.platform.description} · version {__version__} · {mode}",
                        prefs_store=PrefsStore())
    window.show()
    QTimer.singleShot(0, window.gamepad.start)
    code = app.exec()
    if not window.changes_running():
        # Only reads may still be running (they stop within two minutes); they would keep the
        # closed app alive unseen, so end now. Settings and the activity log are already written.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    return code  # a change carries on; the app ends when it has finished (the window said so)
