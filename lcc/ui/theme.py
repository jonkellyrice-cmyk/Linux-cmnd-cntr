"""Colours and small style helpers. Translucent tints so they read in light and dark themes."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase

from lcc.core.model import RiskLevel, Status

STATUS_COLOURS = {
    Status.OK: QColor(46, 160, 67),
    Status.WARNING: QColor(219, 154, 4),
    Status.FAILED: QColor(218, 54, 51),
    Status.UNSUPPORTED: QColor(128, 128, 128),
    Status.UNKNOWN: QColor(128, 128, 128),
}

STATUS_SYMBOLS = {
    Status.OK: "●",
    Status.WARNING: "▲",
    Status.FAILED: "✖",
    Status.UNSUPPORTED: "○",
    Status.UNKNOWN: "?",
}

RISK_COLOURS = {
    RiskLevel.READ_ONLY: QColor(128, 128, 128),
    RiskLevel.LOW: QColor(56, 132, 255),
    RiskLevel.MODERATE: QColor(219, 154, 4),
    RiskLevel.HIGH: QColor(218, 54, 51),
    RiskLevel.DESTRUCTIVE: QColor(160, 0, 0),
}


# Replaced in place at start-up by Plasma's own colours and fixed-width font when the app follows
# the KDE look itself (lcc/ui/desktop_look.py); widgets read them when they are built.
FIXED_FONT: QFont | None = None


def fixed_font() -> QFont:
    return QFont(FIXED_FONT) if FIXED_FONT is not None else QFontDatabase.systemFont(QFontDatabase.FixedFont)


def tint(colour: QColor, alpha: int = 40) -> QColor:
    c = QColor(colour)
    c.setAlpha(alpha)
    return c


def rgba(colour: QColor, alpha: int | None = None) -> str:
    a = colour.alpha() if alpha is None else alpha
    return f"rgba({colour.red()}, {colour.green()}, {colour.blue()}, {a})"


def badge_style(colour: QColor) -> str:
    return (f"QLabel {{ background: {rgba(colour, 45)}; border: 1px solid {rgba(colour, 160)};"
            f" border-radius: 8px; padding: 1px 8px; }}")
