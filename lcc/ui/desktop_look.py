"""Follow the KDE Plasma look (Bazzite's desktop) when Qt cannot load it itself.

Qt from the system (the RPM) loads KDE's own style and colours, so nothing is done there. The
stopgap installer brings its own copy of Qt, which cannot load KDE's plugins; it would show Qt's
plain default look. In a KDE or Gaming Mode session this module then reads Plasma's settings
(the colour scheme with its accent, fonts and icon theme) and applies them: the Fusion style
with Plasma's colours, which is close to Breeze. The status and risk markers take Plasma's own
green, orange, red and blue. It only reads the user's settings files; a missing or broken file
leaves the look as it was. Changes to the Plasma theme apply when the app is next started.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QIcon, QPalette
from PySide6.QtWidgets import QApplication

from lcc.core.model import RiskLevel, Status
from lcc.ui import theme

MAX_FILE_BYTES = 256 * 1024
SCHEME_NAME = re.compile(r"^[A-Za-z0-9 _.+-]{1,100}$")
SETS = ("Window", "View", "Button", "Selection", "Tooltip")


# --- Reading Plasma's settings (pure: paths in, dictionaries out) ---

def read_kconfig(path: Path) -> dict[str, dict[str, str]]:
    """A KDE settings file as {group: {key: value}}. Missing, huge or unreadable: empty."""
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return {}
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    groups: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = groups.setdefault(line[1:-1], {})
        elif current is not None and "=" in line:
            key, value = line.split("=", 1)
            key = key.split("[", 1)[0].strip()  # drop KDE's flags such as key[$e]
            current[key] = value.strip()
    return groups


def merge(*layers: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
    """Later layers win, key by key, as KDE's own settings cascade does."""
    out: dict[str, dict[str, str]] = {}
    for layer in layers:
        for group, keys in layer.items():
            out.setdefault(group, {}).update(keys)
    return out


def plasma_settings(env: dict[str, str], home: Path) -> dict[str, dict[str, str]]:
    """Plasma's settings: the colour scheme file it names, then system and user kdeglobals."""
    config_home = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
    config_dirs = [Path(d) for d in (env.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":") if d]
    data_home = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
    data_dirs = [Path(d) for d in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    globals_ = merge(*[read_kconfig(d / "kdeglobals") for d in reversed(config_dirs)],
                     read_kconfig(config_home / "kdeglobals"))
    name = globals_.get("General", {}).get("ColorScheme", "")
    scheme: dict[str, dict[str, str]] = {}
    if SCHEME_NAME.match(name) and ".." not in name:
        for folder in [data_home, *data_dirs]:
            scheme = read_kconfig(folder / "color-schemes" / f"{name}.colors")
            if scheme:
                break
    return merge(scheme, globals_)


def colour(settings: dict, group: str, key: str) -> QColor | None:
    """A colour written as "r,g,b" or "r,g,b,a"; None if missing or not a colour."""
    parts = settings.get(f"Colors:{group}", {}).get(key, "").split(",")
    try:
        values = [int(p) for p in parts]
    except ValueError:
        return None
    if len(values) not in (3, 4) or not all(0 <= v <= 255 for v in values):
        return None
    return QColor(*values)


def has_colours(settings: dict) -> bool:
    return colour(settings, "Window", "BackgroundNormal") is not None


# --- Turning them into Qt's terms ---

def build_palette(settings: dict, base: QPalette) -> QPalette:
    """Plasma's colour sets mapped to Qt's palette roles, as KDE's own Qt integration does."""
    pal = QPalette(base)

    def put(role, group, key, groups=(QPalette.Active, QPalette.Inactive)):
        c = colour(settings, group, key)
        if c is not None:
            for g in groups:
                pal.setColor(g, role, c)

    every = (QPalette.Active, QPalette.Inactive, QPalette.Disabled)
    put(QPalette.Window, "Window", "BackgroundNormal", every)
    put(QPalette.WindowText, "Window", "ForegroundNormal")
    put(QPalette.Base, "View", "BackgroundNormal", every)
    put(QPalette.AlternateBase, "View", "BackgroundAlternate", every)
    put(QPalette.Text, "View", "ForegroundNormal")
    put(QPalette.PlaceholderText, "View", "ForegroundInactive", every)
    put(QPalette.Button, "Button", "BackgroundNormal", every)
    put(QPalette.ButtonText, "Button", "ForegroundNormal")
    put(QPalette.Highlight, "Selection", "BackgroundNormal")
    put(QPalette.HighlightedText, "Selection", "ForegroundNormal")
    put(QPalette.ToolTipBase, "Tooltip", "BackgroundNormal", every)
    put(QPalette.ToolTipText, "Tooltip", "ForegroundNormal", every)
    put(QPalette.Link, "View", "ForegroundLink", every)
    put(QPalette.LinkVisited, "View", "ForegroundVisited", every)
    put(QPalette.BrightText, "Window", "ForegroundNegative", every)
    for role, group in ((QPalette.WindowText, "Window"), (QPalette.Text, "View"), (QPalette.ButtonText, "Button")):
        put(role, group, "ForegroundInactive", (QPalette.Disabled,))
    if hasattr(QPalette, "Accent"):  # Qt 6.6 and newer
        put(QPalette.Accent, "Selection", "BackgroundNormal", every)
    button = colour(settings, "Button", "BackgroundNormal")
    if button is not None:  # the shades Fusion draws edges and bevels with
        for role, shade in ((QPalette.Light, button.lighter(150)), (QPalette.Midlight, button.lighter(125)),
                            (QPalette.Mid, button.darker(130)), (QPalette.Dark, button.darker(160)),
                            (QPalette.Shadow, button.darker(300))):
            for g in every:
                pal.setColor(g, role, shade)
    focus = colour(settings, "Selection", "BackgroundNormal")
    if focus is not None:  # a disabled selection is a faded accent
        faded = QColor(focus)
        faded.setAlpha(110)
        pal.setColor(QPalette.Disabled, QPalette.Highlight, faded)
    return pal


def marker_colours(settings: dict) -> tuple[dict, dict]:
    """Plasma's green, orange, red and blue for the status and risk markers (only those found)."""
    positive = colour(settings, "Window", "ForegroundPositive")
    neutral = colour(settings, "Window", "ForegroundNeutral")
    negative = colour(settings, "Window", "ForegroundNegative")
    active = colour(settings, "View", "ForegroundActive") or colour(settings, "Selection", "BackgroundNormal")
    inactive = colour(settings, "Window", "ForegroundInactive")
    status = {Status.OK: positive, Status.WARNING: neutral, Status.FAILED: negative,
              Status.UNSUPPORTED: inactive, Status.UNKNOWN: inactive}
    risk = {RiskLevel.READ_ONLY: inactive, RiskLevel.LOW: active, RiskLevel.MODERATE: neutral,
            RiskLevel.HIGH: negative, RiskLevel.DESTRUCTIVE: negative.darker(140) if negative else None}
    return ({k: v for k, v in status.items() if v is not None},
            {k: v for k, v in risk.items() if v is not None})


def font(settings: dict, key: str) -> QFont | None:
    text = settings.get("General", {}).get(key, "")
    f = QFont()
    return f if text and f.fromString(text) else None


def should_follow(style_name: str, env: dict[str, str], home: Path) -> bool:
    """Only when Qt did not load KDE's look itself, and only in a KDE or Gaming Mode session."""
    if style_name.lower() == "breeze":
        return False
    desktops = f"{env.get('XDG_CURRENT_DESKTOP', '')}:{env.get('XDG_SESSION_DESKTOP', '')}".lower()
    if "kde" in desktops or "plasma" in desktops:
        return True
    config_home = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
    return "gamescope" in desktops and (config_home / "kdeglobals").is_file()


# --- Applying (the only part with effects) ---

def apply_desktop_look(app: QApplication, env: dict[str, str] | None = None, home: Path | None = None) -> str:
    """Follow Plasma's look if needed. Returns what was done, in words (for a log line)."""
    env = dict(os.environ if env is None else env)
    home = Path.home() if home is None else home
    if not should_follow(app.style().name(), env, home):
        return "Desktop look: left to Qt (KDE's own style is loaded, or this is not a KDE session)."
    settings = plasma_settings(env, home)
    if not has_colours(settings):
        return "Desktop look: no Plasma colour settings found; Qt's default look is kept."
    app.setStyle("Fusion")
    app.setPalette(build_palette(settings, app.style().standardPalette()))
    status, risk = marker_colours(settings)
    theme.STATUS_COLOURS.update(status)
    theme.RISK_COLOURS.update(risk)
    general = font(settings, "font")
    if general is not None:
        app.setFont(general)
    fixed = font(settings, "fixed")
    if fixed is not None:
        theme.FIXED_FONT = fixed
    data_dirs = [d for d in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    folders = [str(Path(env.get("XDG_DATA_HOME") or home / ".local/share") / "icons")] + [f"{d}/icons" for d in data_dirs]
    QIcon.setThemeSearchPaths(list(dict.fromkeys(QIcon.themeSearchPaths() + folders)))
    icons = settings.get("Icons", {}).get("Theme", "breeze")
    if SCHEME_NAME.match(icons):
        QIcon.setThemeName(icons)
    name = settings.get("General", {}).get("ColorScheme", "") or "custom"
    return f"Desktop look: following the Plasma colour scheme {name!r} with the Fusion style."
