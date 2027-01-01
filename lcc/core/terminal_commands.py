"""Terminal Commands: a fixed list of ready-made commands, each run in a terminal window you can
see, or copied to paste yourself.

A command is a template with fields ({folder}, say). The person fills the fields in a form:
each field offers known choices and also accepts typed text. Every value must match its field's
pattern and is inserted as one shell word (quoted), so a value can never become a second command.
The terminal runs as the person, with no more power than their own account; anything that needs
an administrator uses sudo, which asks for the password in that terminal.

Only this module asks for a terminal (lcc.backends.exec.open_terminal), and only with a command
it built from this list (tests/security checks that).
"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

from lcc.backends import exec as exec_backend

SOURCE_FOLDER_FILE = "/usr/local/lib/linux-command-center/source-folder"
DEFAULT_FOLDER = "~/Linux-cmnd-cntr"  # where `git clone` puts it, from the home folder
REPOSITORY = "https://github.com/jonkellyrice-cmyk/Linux-cmnd-cntr.git"

# A folder: absolute, or under the home folder (~/...). No control characters.
FOLDER = re.compile(r"(/|~/)[^\x00-\x1f\x7f]{0,4000}")


class CommandError(Exception):
    pass


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    pattern: re.Pattern
    help: str = ""
    options: Callable[[], list[str]] = field(default=lambda: [])


@dataclass(frozen=True)
class TerminalCommand:
    id: str
    title: str
    explanation: str
    template: str  # shell text; {name} marks a field
    fields: tuple[Field, ...] = ()
    admin: bool = False  # may ask for an administrator password (sudo in the terminal, or the system's dialog)
    icon: tuple[str, ...] = ("utilities-terminal",)  # freedesktop icon names, first one found is used


def recorded_source_folder(path: str = SOURCE_FOLDER_FILE) -> str | None:
    """The folder the app was installed from, if packaging/install.sh recorded a sensible one."""
    try:
        text = Path(path).read_text(encoding="utf-8")[:4097]
    except (OSError, ValueError):
        return None
    lines = text.splitlines()
    folder = lines[0] if len(lines) == 1 else ""
    return folder if folder.startswith("/") and FOLDER.fullmatch(folder) else None


def folder_choices() -> list[str]:
    recorded = recorded_source_folder()
    return [recorded] if recorded else [DEFAULT_FOLDER]


def shell_word(value: str) -> str:
    """One shell word. A leading ~/ stays unquoted so the shell still expands it."""
    if value.startswith("~/"):
        rest = value[2:]
        return "~/" + shlex.quote(rest) if rest else "~/"
    return shlex.quote(value)


def render(command: TerminalCommand, values: Mapping[str, str]) -> str:
    """The command with its fields filled in, or CommandError naming the field that is wrong."""
    words = {}
    for f in command.fields:
        value = str(values.get(f.name, "")).strip()
        if not value:
            raise CommandError(f"Fill in “{f.label}”.")
        if not f.pattern.fullmatch(value):
            raise CommandError(f"“{f.label}” does not look right.{(' ' + f.help) if f.help else ''}")
        words[f.name] = shell_word(value)
    unknown = set(values) - set(words)
    if unknown:
        raise CommandError(f"Unknown field: {sorted(unknown)[0]}")
    return command.template.format(**words)


FOLDER_FIELD = Field("folder", "Repository folder", FOLDER,
                     "A folder such as ~/Linux-cmnd-cntr or /var/home/you/Linux-cmnd-cntr.", folder_choices)

# Pin the version running now: ostree counts deployments in the same order as rpm-ostree lists them.
PIN_BOOTED = ("sudo ostree admin pin \"$(rpm-ostree status --json | jq '.deployments | map(.booted) | index(true)')\""
              " && rpm-ostree status")

COMMANDS: tuple[TerminalCommand, ...] = (
    TerminalCommand(
        "update_everything", "Update everything",
        "Bazzite's own full update: the system, your apps and any containers, all at once. The new system "
        "version is used after a restart.",
        "ujust update", admin=True, icon=("system-upgrade", "update-high")),
    TerminalCommand(
        "update_app", "Update Linux Command Center",
        "Downloads the newest version into your repository folder and installs it, then builds your "
        "home-made apps (My Apps); then you open the app again. Also use this if the app stops opening "
        "after a big system update. The first app build downloads KDE's build kit (about 1-2 GB, once).",
        "cd {folder} && git pull --ff-only && sudo ./packaging/install.sh && ./packaging/build-apps.sh",
        (FOLDER_FIELD,), admin=True, icon=("system-software-update", "view-refresh")),
    TerminalCommand(
        "build_apps", "Build my apps",
        "Builds and installs your home-made apps (My Apps) from your repository folder, without updating "
        "anything else. Only apps that changed are rebuilt. No password needed: they are for your user.",
        "cd {folder} && ./packaging/build-apps.sh", (FOLDER_FIELD,), icon=("run-build-install", "run-build")),
    TerminalCommand(
        "firmware_updates", "Update firmware",
        "Checks for and installs firmware updates for the motherboard, drives and other devices (through "
        "fwupd, the standard Linux firmware updater). Some are installed during the next restart.",
        "fwupdmgr refresh --force; fwupdmgr update || [ $? -eq 2 ]",  # 2 means "nothing to update"
        admin=True, icon=("hwinfo", "computer")),
    TerminalCommand(
        "bazzite_menu", "Bazzite's helpers menu",
        "Opens Bazzite's own menu of ready-made setup tasks (for example Decky Loader, Waydroid for Android "
        "apps, controller and audio fixes). Pick one with the arrow keys and Enter. The first time, it "
        "downloads the menu from Bazzite's GitHub.",
        "ujust pick", icon=("view-list-icons", "applications-games")),
    TerminalCommand(
        "pin_version", "Keep this system version",
        "Marks the system version running now as permanent, so later updates never remove it: a safe version "
        "to go back to at startup. Then shows the list of versions, with this one marked as pinned.",
        PIN_BOOTED, admin=True, icon=("pin", "window-pin")),
    TerminalCommand(
        "restart_to_bios", "Restart into the BIOS/UEFI setup",
        "Restarts straight into the computer's firmware settings, without pressing keys at startup. It asks "
        "you to press Enter first: save your work before you do.",
        "read -r -p 'Save your work first. Press Enter to restart into the BIOS/UEFI setup, or close this "
        "window to cancel. ' _ && systemctl reboot --firmware-setup",
        icon=("preferences-system-startup", "system-reboot")),
    TerminalCommand(
        "open_app", "Open the app from the terminal",
        "Starts the app with its messages shown in the terminal. Useful if it will not open from the app "
        "menu: the terminal shows why.",
        "linux-command-center", icon=("utilities-terminal", "system-run")),
    TerminalCommand(
        "remove_app", "Remove Linux Command Center",
        "Removes the app and its menu entry. Your settings and self-test reports are kept.",
        "cd {folder} && sudo ./packaging/uninstall.sh", (FOLDER_FIELD,), admin=True,
        icon=("edit-delete", "list-remove")),
    TerminalCommand(
        "clone_repo", "Download the repository again",
        "Only if the repository folder is gone: downloads a fresh copy into your home folder. Then use "
        "“Update Linux Command Center”.",
        f"cd ~ && git clone {REPOSITORY}", icon=("folder-download", "download")),
)


def get(command_id: str) -> TerminalCommand:
    for c in COMMANDS:
        if c.id == command_id:
            return c
    raise CommandError(f"Unknown command: {command_id}")


def run_in_terminal(command_id: str, values: Mapping[str, str],
                    opener: Callable[[str], str] = exec_backend.open_terminal) -> str:
    """Open a terminal window that shows and runs the filled-in command. Returns the terminal used."""
    return opener(render(get(command_id), values))
