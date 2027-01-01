"""My Apps: the home-made apps in the repository's apps/ folder.

They are built and installed as Flatpaks for the person's user by packaging/build-apps.sh (the
"Update Linux Command Center" and "Build my apps" Terminal Commands run it). This module only lists
them, asks Flatpak which are installed, and starts one; it never builds or installs anything.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from lcc.backends import exec as exec_backend


@dataclass(frozen=True)
class HomeApp:
    id: str            # Flatpak app id, "local.lcc.<Name>"; also apps/<folder>/<id>.yml
    folder: str        # apps/<folder>
    name: str
    description: str
    icon: tuple[str, ...]  # freedesktop icon names, first one found is used


APPS: tuple[HomeApp, ...] = (
    HomeApp(
        "local.lcc.DeskClock", "desk-clock", "Desk Clock",
        "A clock for the desktop: drag it anywhere, resize it, change its look. Alarms, timers, "
        "countdowns to a time of day and a stopwatch, each with spoken warnings at the interval you "
        "choose. An optional Big Ben chime on the hour, and a speaker button for sound on or off.",
        ("local.lcc.DeskClock", "preferences-system-time", "clock")),
)

LIST_ARGS = ("list", "--app", "--user", "--columns=application")


def get(app_id: str) -> HomeApp:
    for app in APPS:
        if app.id == app_id:
            return app
    raise KeyError(app_id)


def parse_installed(text: str) -> set[str]:
    return {line.strip() for line in text.splitlines() if line.strip()}


def installed_ids(run: Callable[..., exec_backend.ExecResult] | None = None) -> set[str] | None:
    """The ids of the home-made apps installed for this user; None if Flatpak could not be asked."""
    run = run or exec_backend.Executor().run
    try:
        res = run("flatpak", LIST_ARGS, timeout=20)
    except (exec_backend.ExecRefused, exec_backend.ProgramUnavailable, OSError):
        return None
    if not res.ok:
        return None
    ours = {app.id for app in APPS}
    return parse_installed(res.stdout) & ours


def launch(app_id: str, launcher: Callable[[str], None] = exec_backend.launch_home_app) -> None:
    """Start one of APPS (anything else is refused before Flatpak is asked)."""
    launcher(get(app_id).id)
