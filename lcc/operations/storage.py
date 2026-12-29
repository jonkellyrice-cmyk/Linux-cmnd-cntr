"""Storage: drives, partitions, free space, mounts and drive health. All read-only."""
from __future__ import annotations

import json

from lcc.backends.dbus import DBusUnavailable
from lcc.core.model import Effect, Gauge, Result, RiskLevel, Status, Table, worst
from lcc.core.registry import Category, Operation, Registry
from lcc.operations._common import dbus_unavailable, human_bytes, human_duration, percent, run_program

# ---------------------------------------------------------------- devices

LSBLK_ARGS = ("--json", "--bytes", "--output",
              "NAME,PATH,TYPE,SIZE,MODEL,SERIAL,TRAN,RM,FSTYPE,LABEL,MOUNTPOINTS")
_HIDDEN_TYPES = {"loop", "zram"}


def _mounts_text(dev: dict) -> str:
    points = dev.get("mountpoints") or ([dev["mountpoint"]] if dev.get("mountpoint") else [])
    points = [p for p in points if p]
    if not points:
        return "Not mounted"
    if len(points) > 3:
        return ", ".join(points[:3]) + f" (+{len(points) - 3} more)"
    return ", ".join(points)


def parse_lsblk(text: str) -> Result:
    data = json.loads(text)
    rows: list[tuple[str, ...]] = []
    hidden = 0
    disks = 0

    def visit(dev: dict, depth: int) -> None:
        nonlocal hidden, disks
        kind = dev.get("type", "")
        # zram swap is reported with type "disk", so also match by name.
        if kind in _HIDDEN_TYPES or (dev.get("name") or "").startswith(tuple(_HIDDEN_TYPES)):
            hidden += 1
            return
        if kind == "disk":
            disks += 1
        name = ("    " * depth + ("└ " if depth else "")) + (dev.get("name") or "")
        what = {"disk": "Drive", "part": "Partition", "crypt": "Encrypted volume",
                "lvm": "Logical volume", "rom": "Optical drive"}.get(kind, kind.capitalize())
        if dev.get("rm") in (True, "1", 1) and kind == "disk":
            what = "Removable drive"
        desc = " ".join(x for x in (dev.get("model") or "", f"({dev['tran'].upper()})" if dev.get("tran") else "") if x)
        fs = dev.get("fstype") or ""
        if dev.get("label"):
            fs = f"{fs} “{dev['label']}”" if fs else f"“{dev['label']}”"
        size = dev.get("size")
        rows.append((name, what, desc.strip(), human_bytes(int(size)) if size is not None else "—",
                     fs or "—", _mounts_text(dev)))
        for child in dev.get("children") or []:
            visit(child, depth + 1)

    for dev in data.get("blockdevices", []):
        visit(dev, 0)

    summary = f"{disks} drive{'s' if disks != 1 else ''} found."
    if hidden:
        summary += f" {hidden} virtual device{'s' if hidden != 1 else ''} (loop/zram) hidden."
    table = Table("Storage devices", ("Device", "Type", "Model / connection", "Size", "Filesystem", "Mounted at"),
                  tuple(rows))
    return Result(Status.OK if disks else Status.UNKNOWN, summary, (table,))


def run_list_devices(_params, ctx) -> Result:
    return run_program(ctx, "lsblk", LSBLK_ARGS, lambda r: parse_lsblk(r.stdout))


# ---------------------------------------------------------------- free space

def usage_status(fraction: float) -> Status:
    if fraction >= 0.98:
        return Status.FAILED
    if fraction >= 0.90:
        return Status.WARNING
    return Status.OK


def build_free_space(entries: list[tuple[str, str, str, int, int, int]]) -> Result:
    """entries: (mountpoint, device, fstype, total, used, free) — already deduplicated."""
    if not entries:
        return Result(Status.UNKNOWN, "No mounted drives were found.")
    gauges, rows, statuses = [], [], []
    for mount, device, fstype, total, used, free in entries:
        # As df does: space reserved for the system (ext4 keeps 5%) is not free for you.
        frac = used / (used + free) if used + free else 0.0
        st = usage_status(frac)
        statuses.append(st)
        gauges.append(Gauge(mount, f"{human_bytes(free)} free of {human_bytes(total)}", frac, st))
        rows.append((mount, device, fstype, human_bytes(total), human_bytes(used), human_bytes(free), percent(frac)))
    overall = worst(*statuses)
    summary = {Status.OK: "All drives have enough free space.",
               Status.WARNING: "At least one drive is more than 90% full.",
               Status.FAILED: "At least one drive is almost completely full."}[overall]
    table = Table("Details", ("Mounted at", "Device", "Filesystem", "Size", "Used", "Free", "Used %"),
                  tuple(rows), tuple(statuses))
    return Result(overall, summary, (*gauges, table))


_PSEUDO_FS = {"tmpfs", "devtmpfs", "squashfs", "overlay", "composefs", "erofs", "ramfs", "efivarfs"}


def _familiar(mount: str) -> tuple[int, int, str]:
    order = {"/": 0, "/home": 1, "/var": 2}
    return (order.get(mount, 4 if mount.startswith("/sysroot") else 3), len(mount), mount)


def run_free_space(_params, ctx) -> Result:
    import psutil

    by_fs: dict[tuple[str, int], tuple] = {}
    for part in psutil.disk_partitions(all=False):
        mount = part.mountpoint
        hidden = mount.startswith(("/proc", "/sys", "/snap")) or (
            mount.startswith("/run") and not mount.startswith("/run/media/"))  # USB drives, SD cards
        if part.fstype in _PSEUDO_FS or hidden:
            continue
        try:
            u = psutil.disk_usage(mount)
        except OSError:
            continue
        # The same filesystem is often mounted at several places (atomic systems: /, /var, /home,
        # /sysroot). Show it once, under the most familiar name.
        key = (part.device, u.total)
        entry = (mount, part.device, part.fstype, u.total, u.used, u.free)
        if key not in by_fs or _familiar(mount) < _familiar(by_fs[key][0]):
            by_fs[key] = entry
    entries = sorted(by_fs.values())
    result = build_free_space(entries)
    return Result(result.status, result.summary, result.sections,
                  technical="psutil.disk_partitions() + statvfs() on each mount point")


# ---------------------------------------------------------------- mounts

_VIRTUAL_FS = _PSEUDO_FS | {"proc", "sysfs", "cgroup", "cgroup2", "devpts", "mqueue", "debugfs",
                            "tracefs", "securityfs", "pstore", "bpf", "configfs", "fusectl",
                            "hugetlbfs", "autofs", "binfmt_misc", "nsfs", "rpc_pipefs", "selinuxfs",
                            "fuse.portal", "fuse.gvfsd-fuse"}


def _unescape(field: str) -> str:
    # mountinfo escapes space, tab, newline and backslash as octal.
    return (field.replace("\\040", " ").replace("\\011", "\t")
            .replace("\\012", "\n").replace("\\134", "\\"))


def parse_mountinfo(text: str) -> Result:
    rows = []
    for line in text.splitlines():
        if " - " not in line:
            continue
        left, right = line.split(" - ", 1)
        lparts, rparts = left.split(), right.split()
        if len(lparts) < 6 or len(rparts) < 2:
            continue
        mount_point, opts = _unescape(lparts[4]), lparts[5]
        root = _unescape(lparts[3])
        fstype, source = rparts[0], _unescape(rparts[1])
        if fstype in _VIRTUAL_FS:
            continue
        access = "Read-only" if "ro" in opts.split(",") else "Read-write"
        sub = "" if root == "/" else root
        rows.append((mount_point, source + (f" [{sub}]" if sub else ""), fstype, access))
    rows.sort()
    table = Table("Mounted drives and folders", ("Mounted at", "Source", "Filesystem", "Access"), tuple(rows))
    return Result(Status.OK if rows else Status.UNKNOWN,
                  f"{len(rows)} mounted filesystem{'s' if len(rows) != 1 else ''}.", (table,))


def run_mounts(_params, ctx) -> Result:
    text = ctx.files.read("proc/self/mountinfo")
    if text is None:
        return Result(Status.UNSUPPORTED, "Mount information is not available.")
    r = parse_mountinfo(text)
    return Result(r.status, r.summary, r.sections, technical="read /proc/self/mountinfo", raw_output=text)


# ---------------------------------------------------------------- health

UDISKS = "org.freedesktop.UDisks2"
_DRIVE = "org.freedesktop.UDisks2.Drive"
_ATA = "org.freedesktop.UDisks2.Drive.Ata"
_NVME = "org.freedesktop.UDisks2.NVMe.Controller"


def _kelvin_to_c(k) -> str:
    try:
        k = float(k)
    except (TypeError, ValueError):
        return "—"
    return "—" if k <= 0 else f"{k - 273.15:.0f} °C"


def build_health(objects: dict) -> Result:
    rows, statuses = [], []
    for path in sorted(objects):
        ifaces = objects[path]
        drive = ifaces.get(_DRIVE)
        if not drive:
            continue
        name = " ".join(x for x in (drive.get("Vendor", ""), drive.get("Model", "")) if x).strip() or path.rsplit("/", 1)[-1]
        size = human_bytes(drive.get("Size")) if drive.get("Size") else "—"
        serial = drive.get("Serial", "") or "—"
        ata, nvme = ifaces.get(_ATA), ifaces.get(_NVME)
        if ata is not None:
            if not ata.get("SmartSupported"):
                st, health, temp, age = Status.UNSUPPORTED, "Drive does not report health", "—", "—"
            elif not ata.get("SmartEnabled"):
                st, health, temp, age = Status.UNKNOWN, "Health reporting is turned off", "—", "—"
            elif not ata.get("SmartUpdated"):
                st, health, temp, age = Status.UNKNOWN, "No health data collected yet", "—", "—"
            else:
                failing = bool(ata.get("SmartFailing"))
                bad_attrs = int(ata.get("SmartNumAttributesFailing", 0) or 0)
                bad_sectors = int(ata.get("SmartNumBadSectors", 0) or 0)
                if failing:
                    st, health = Status.FAILED, "Drive predicts it will fail soon"
                elif bad_attrs or bad_sectors:
                    st = Status.WARNING
                    health = f"{bad_attrs} warning value(s), {bad_sectors} bad sector(s)"
                else:
                    st, health = Status.OK, "Good"
                temp = _kelvin_to_c(ata.get("SmartTemperature"))
                secs = ata.get("SmartPowerOnSeconds") or 0
                age = human_duration(secs) if secs else "—"
        elif nvme is not None:
            if not nvme.get("SmartUpdated"):
                st, health, temp, age = Status.UNKNOWN, "No health data collected yet", "—", "—"
            else:
                warnings = [w for w in (nvme.get("SmartCriticalWarning") or []) if w]
                if warnings:
                    st, health = Status.FAILED, "Critical warning: " + ", ".join(warnings)
                else:
                    st, health = Status.OK, "Good"
                temp = _kelvin_to_c(nvme.get("SmartTemperature"))
                hours = nvme.get("SmartPowerOnHours") or 0
                age = human_duration(int(hours) * 3600) if hours else "—"
        else:
            st, health, temp, age = Status.UNSUPPORTED, "Drive does not report health", "—", "—"
        statuses.append(st)
        rows.append((name, serial, size, health, temp, age))
    if not rows:
        return Result(Status.UNKNOWN, "No drives were reported.")

    def named(status: Status) -> str:
        return "; ".join(f"{r[0]} ({r[2]}): {r[3]}" for r, s in zip(rows, statuses) if s is status)
    reported = [st for st in statuses if st is not Status.UNSUPPORTED]
    overall = worst(*reported) if reported else Status.UNSUPPORTED
    summary = {
        Status.OK: "All drives that report health say they are healthy.",
        Status.UNKNOWN: "Health could not be read for every drive.",
        Status.UNSUPPORTED: "Some drives do not report health information.",
        Status.WARNING: f"A drive reports warnings: {named(Status.WARNING)}. Back up important files.",
        Status.FAILED: f"A drive reports a serious problem: {named(Status.FAILED)}. Back up important files "
                       "from it now, and replace it.",
    }[overall]
    if overall is Status.OK and Status.UNSUPPORTED in statuses:
        summary = "No drive reports a problem; some drives do not report health at all."
    table = Table("Drive health", ("Drive", "Serial number", "Size", "Health", "Temperature", "Powered on for"),
                  tuple(rows), tuple(statuses))
    return Result(overall, summary, (table,))


def run_health(_params, ctx) -> Result:
    technical = "D-Bus: org.freedesktop.UDisks2 GetManagedObjects (cached SMART / NVMe health properties)"
    try:
        objects = ctx.system_bus.managed_objects(UDISKS, "/org/freedesktop/UDisks2")
    except DBusUnavailable as exc:
        return dbus_unavailable(exc, "The disk service (UDisks2)", technical)
    r = build_health(objects)
    return Result(r.status, r.summary, r.sections, technical=technical)


# ---------------------------------------------------------------- registration

def register(reg: Registry) -> None:
    reg.register(Operation(
        id="storage.list_devices", title="Show Storage Devices", category=Category.STORAGE,
        summary="Lists the drives connected to your computer, their partitions, sizes and where they are "
                "mounted. Nothing on your drives is changed.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_HARDWARE,), run=run_list_devices,
        technical="lsblk " + " ".join(LSBLK_ARGS), keywords=("disk", "drive", "partition", "lsblk", "ssd", "nvme", "usb")))
    reg.register(Operation(
        id="storage.free_space", title="Check Free Space", category=Category.STORAGE,
        summary="Shows how full each mounted drive is and warns when one is nearly full.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SYSTEM_STATE,), run=run_free_space,
        technical="statvfs() on each mounted filesystem", keywords=("disk", "space", "full", "df", "capacity")))
    reg.register(Operation(
        id="storage.health", title="Check Drive Health", category=Category.STORAGE,
        summary="Shows the health status that each drive reports about itself (SMART for SATA drives, "
                "health log for NVMe drives). Reads stored values only; no test is started.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_HARDWARE,), run=run_health,
        technical="UDisks2 drive properties over D-Bus", keywords=("smart", "nvme", "failing", "ssd", "disk")))
    reg.register(Operation(
        id="storage.mounts", title="Show Mounted Drives", category=Category.STORAGE,
        summary="Lists every drive and network share that is currently mounted, where, and whether it "
                "is read-only.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SYSTEM_STATE,), run=run_mounts,
        technical="/proc/self/mountinfo", keywords=("mount", "findmnt", "share")))
