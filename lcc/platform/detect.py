"""Facts about the computer the app runs on, and the context operations receive."""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass, field

from lcc.backends.app_update import AppUpdater
from lcc.backends.dbus import DBusClient
from lcc.backends.exec import Executor
from lcc.backends.polkit_gate import FreshAuthGate
from lcc.backends.procfs import FileSource
from lcc.backends.systemd_control import SystemdControl
from lcc.platform.profiles import Family, Profile, classify, profile_for


def parse_os_release(text: str | None) -> dict[str, str]:
    """Parse /etc/os-release (KEY=value, optionally quoted). Never executes it."""
    out: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        try:
            parts = shlex.split(value)
            value = parts[0] if parts else ""
        except ValueError:
            value = value.strip("\"'")
        out[key.strip()] = value
    return out


@dataclass(frozen=True)
class Platform:
    os_id: str = ""
    os_name: str = ""
    variant: str = ""
    is_atomic: bool = False
    is_bazzite: bool = False
    desktop: str = ""
    has_nvidia: bool = False
    in_flatpak: bool = False
    # Phase 6: which family of Linux, and so which system-update tool applies.
    family: Family = Family.OTHER

    @property
    def description(self) -> str:
        return self.os_name or self.os_id or "Unknown Linux"

    @property
    def profile(self) -> Profile:
        return profile_for(self.family)


def detect(files: FileSource, env: dict[str, str] | None = None) -> Platform:
    env = os.environ if env is None else env
    rel = parse_os_release(files.read("etc/os-release") or files.read("usr/lib/os-release"))
    os_id = rel.get("ID", "")
    atomic = files.read("run/ostree-booted") is not None
    return Platform(
        os_id=os_id,
        os_name=rel.get("PRETTY_NAME") or rel.get("NAME", ""),
        variant=rel.get("VARIANT_ID", ""),
        is_atomic=atomic,
        is_bazzite=os_id == "bazzite" or "bazzite" in rel.get("ID_LIKE", "").split(),
        desktop=env.get("XDG_CURRENT_DESKTOP", ""),
        has_nvidia=files.read("proc/driver/nvidia/version") is not None,
        in_flatpak=files.read(".flatpak-info") is not None,
        family=classify(rel, atomic),
    )


@dataclass
class Context:
    """Everything an operation runner may use. Built once at start-up."""

    files: FileSource = field(default_factory=FileSource)
    executor: Executor = field(default_factory=Executor)
    system_bus: DBusClient = field(default_factory=lambda: DBusClient("SYSTEM"))
    platform: Platform = field(default_factory=Platform)
    # Phase 4: the only way to ask systemd for a change; used only by lcc.operations.advanced.
    systemd_control: SystemdControl = field(default_factory=SystemdControl)
    # Phase 5: a fresh administrator password before any destructive operation (none is approved).
    fresh_auth: FreshAuthGate = field(default_factory=FreshAuthGate)
    # The only way the app updates itself; used only by lcc.operations.app_update.
    app_update: AppUpdater = field(default_factory=AppUpdater)

    @classmethod
    def default(cls) -> "Context":
        files = FileSource("/")
        return cls(files=files, platform=detect(files))
