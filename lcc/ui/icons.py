"""An icon for every category and operation, named from the freedesktop/Breeze icon themes.

Each operation lists its first choice and fallbacks, because icon themes differ in what they ship;
the first one the theme has is used. A test checks that every operation has an entry.
"""
from __future__ import annotations

from PySide6.QtGui import QIcon

from lcc.core.registry import Category

CATEGORY_ICONS = {
    Category.STORAGE: "drive-harddisk", Category.HARDWARE: "computer", Category.GRAPHICS: "video-display",
    Category.PROCESSES: "utilities-system-monitor", Category.NETWORK: "network-wired",
    Category.SOFTWARE: "system-software-install", Category.SYSTEM: "preferences-system",
    Category.MAINTENANCE: "system-software-update",
    Category.ADVANCED: "preferences-system-services",
}

OPERATION_ICONS: dict[str, tuple[str, ...]] = {
    "storage.list_devices": ("drive-multidisk", "drive-harddisk"),
    "storage.free_space": ("disk-quota", "drive-harddisk"),
    "storage.health": ("security-medium", "dialog-information"),
    "storage.mounts": ("drive-removable-media", "drive-harddisk"),
    "hardware.cpu": ("preferences-devices-cpu", "cpu", "computer"),
    "hardware.memory": ("memory", "media-flash"),
    "hardware.temperatures": ("temperature-normal", "weather-clear"),
    "hardware.usb": ("drive-removable-media-usb", "media-removable"),
    "gpu.list": ("video-display", "video-card"),
    "gpu.nvidia_status": ("video-card", "hwinfo", "video-display"),
    "process.list": ("view-process-all", "utilities-system-monitor"),
    "process.top": ("office-chart-line", "utilities-system-monitor"),
    "network.adapters": ("network-card", "network-wired"),
    "network.ip": ("network-wired", "network-workgroup"),
    "network.dns": ("network-server", "server-database"),
    "network.connectivity": ("network-wireless-connected-100", "network-connect", "internet-web-browser"),
    "system.about": ("help-about", "dialog-information"),
    "system.uptime": ("chronometer", "clock"),
    "system.deployments": ("view-history", "document-open-recent"),
    "system.recent_warnings": ("dialog-warning",),
    "system.services_failed": ("dialog-error",),
    "system.service_logs": ("text-x-log", "text-plain"),
    "software.flatpaks": ("applications-all", "view-list-icons"),
    "software.updates_available": ("system-software-update", "update-none"),
    "software.app_details": ("documentinfo", "dialog-information"),
    "software.package_updates": ("package-x-generic", "system-software-update"),
    "maintenance.update_apps": ("update-low", "system-software-update"),
    "maintenance.install_app": ("download", "list-add"),
    "maintenance.remove_app": ("edit-delete", "list-remove"),
    "maintenance.system_update": ("system-software-update", "update-high"),
    "maintenance.system_rollback": ("edit-undo", "view-history"),
    "maintenance.update_self": ("system-software-update", "view-refresh"),
    "maintenance.clean_cache": ("edit-clear-all", "edit-clear"),
    "advanced.service_start": ("media-playback-start",),
    "advanced.service_stop": ("media-playback-stop",),
    "advanced.service_restart": ("view-refresh", "system-reboot"),
    "advanced.service_enable": ("system-run", "go-up"),
    "advanced.service_disable": ("process-stop", "go-down"),
}


SIDEBAR_ICONS = {"All operations": ("view-list-details",), "Favourites": ("starred", "emblem-favorite", "rating"),
                 "Recent": ("document-open-recent",)}


def first_icon(names: tuple[str, ...]) -> QIcon:
    for name in names:
        if QIcon.hasThemeIcon(name):
            return QIcon.fromTheme(name)
    return QIcon.fromTheme(names[-1]) if names else QIcon()


def operation_icon(op_id: str, category: Category) -> QIcon:
    return first_icon(OPERATION_ICONS.get(op_id, ()) + (CATEGORY_ICONS[category],))
