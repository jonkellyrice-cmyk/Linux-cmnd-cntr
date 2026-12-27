"""Graphics: list GPUs and NVIDIA driver status. All read-only."""
from __future__ import annotations

import csv
import io

from lcc.backends.procfs import FileSource
from lcc.core.model import Effect, Gauge, KeyValue, Result, RiskLevel, Status, Table, worst
from lcc.core.registry import Category, Operation, Registry
from lcc.operations._common import run_program

_VENDORS = {"0x10de": "NVIDIA", "0x1002": "AMD", "0x8086": "Intel", "0x1af4": "Virtual (virtio)",
            "0x15ad": "Virtual (VMware)", "0x1234": "Virtual (QEMU)"}
_DRIVER_NOTES = {
    "nvidia": "NVIDIA proprietary driver",
    "nouveau": "Open-source driver (limited performance)",
    "amdgpu": "AMD open-source driver",
    "radeon": "Older AMD driver",
    "i915": "Intel driver",
    "xe": "Intel driver (Xe)",
}


def read_gpus(files: FileSource) -> list[tuple[str, str, str, str, bool]]:
    """(card, vendor-id, device-id, driver, is_boot_vga) for each primary DRM card."""
    out = []
    for card in files.listdir("sys/class/drm"):
        if not card.startswith("card") or "-" in card:  # skip connectors like card0-HDMI-A-1
            continue
        base = f"sys/class/drm/{card}/device"
        vendor = files.read_strip(f"{base}/vendor")
        if not vendor:
            continue
        device = files.read_strip(f"{base}/device") or "?"
        driver = files.readlink_name(f"{base}/driver") or "none"
        boot = files.read_strip(f"{base}/boot_vga") == "1"
        out.append((card, vendor, device, driver, boot))
    return out


def build_gpus(gpus) -> Result:
    if not gpus:
        return Result(Status.UNSUPPORTED, "No graphics devices were found.")
    rows, statuses = [], []
    for card, vendor, device, driver, boot in gpus:
        vname = _VENDORS.get(vendor, vendor)
        note = _DRIVER_NOTES.get(driver, driver)
        st = Status.OK
        if driver == "none":
            st, note = Status.WARNING, "No driver loaded"
        elif vendor == "0x10de" and driver == "nouveau":
            st = Status.WARNING
        statuses.append(st)
        rows.append((vname, f"{vendor[2:]}:{device[2:]}", note, "Yes" if boot else "No", card))
    overall = worst(*statuses)
    n = len(rows)
    summary = f"{n} graphics device{'s' if n != 1 else ''} found."
    if overall is Status.WARNING:
        summary += " One or more is not using its full-featured driver."
    return Result(overall, summary,
                  (Table("Graphics devices", ("Maker", "PCI ID", "Driver", "Primary display", "Card"),
                         tuple(rows), tuple(statuses)),))


def run_list(_params, ctx) -> Result:
    r = build_gpus(read_gpus(ctx.files))
    return Result(r.status, r.summary, r.sections, technical="read /sys/class/drm/card*/device")


NVIDIA_FIELDS = ("name", "driver_version", "temperature.gpu", "utilization.gpu", "memory.used",
                 "memory.total", "power.draw", "power.limit", "pstate", "fan.speed")
NVIDIA_ARGS = ("--query-gpu=" + ",".join(NVIDIA_FIELDS), "--format=csv,noheader,nounits")


def _num(v: str) -> float | None:
    try:
        return float(v)
    except ValueError:
        return None  # "[N/A]", "[Not Supported]"


def parse_nvidia_smi(text: str) -> Result:
    rows = [r for r in csv.reader(io.StringIO(text), skipinitialspace=True) if r]
    if not rows:
        raise ValueError("no GPUs in nvidia-smi output")
    sections, statuses = [], []
    for i, r in enumerate(rows):
        if len(r) != len(NVIDIA_FIELDS):
            raise ValueError(f"unexpected nvidia-smi row: {r!r}")
        d = dict(zip(NVIDIA_FIELDS, (x.strip() for x in r)))
        temp, util = _num(d["temperature.gpu"]), _num(d["utilization.gpu"])
        mu, mt = _num(d["memory.used"]), _num(d["memory.total"])
        pd, pl = _num(d["power.draw"]), _num(d["power.limit"])
        fan = _num(d["fan.speed"])
        st = Status.OK if temp is None or temp < 85 else Status.WARNING
        statuses.append(st)
        title = d["name"] if len(rows) == 1 else f"GPU {i}: {d['name']}"
        pairs = (
            ("Graphics card", d["name"]),
            ("Driver version", d["driver_version"]),
            ("Temperature", f"{temp:.0f} °C" if temp is not None else "Not reported"),
            ("Load", f"{util:.0f}%" if util is not None else "Not reported"),
            ("Video memory", f"{mu:.0f} MiB used of {mt:.0f} MiB" if mu is not None and mt else "Not reported"),
            ("Power", f"{pd:.0f} W of {pl:.0f} W limit" if pd is not None and pl else "Not reported"),
            ("Fan", f"{fan:.0f}%" if fan is not None else "Not reported"),
            ("Performance state", d["pstate"] + " (P0 = fastest)" if d["pstate"].startswith("P") else d["pstate"]),
        )
        sections.append(KeyValue(title, pairs))
        if mu is not None and mt:
            gauge_title = "Video memory" if len(rows) == 1 else f"GPU {i} video memory"
            sections.append(Gauge(gauge_title, f"{mu:.0f} of {mt:.0f} MiB", mu / mt, Status.OK))
    overall = worst(*statuses)
    first = dict(zip(NVIDIA_FIELDS, rows[0]))
    summary = f"NVIDIA driver {first['driver_version'].strip()} is working."
    if overall is Status.WARNING:
        summary += " The graphics card is running hot."
    return Result(overall, summary, tuple(sections))


def run_nvidia(_params, ctx) -> Result:
    if not ctx.platform.has_nvidia and not ctx.executor.available("nvidia-smi"):
        return Result(Status.UNSUPPORTED, "The NVIDIA driver is not loaded on this computer.",
                      technical="/proc/driver/nvidia/version not present")
    return run_program(ctx, "nvidia-smi", NVIDIA_ARGS, lambda r: parse_nvidia_smi(r.stdout))


def register(reg: Registry) -> None:
    reg.register(Operation(
        id="gpu.list", title="Identify Graphics Cards", category=Category.GRAPHICS,
        summary="Lists the graphics cards in your computer and which driver each one is using.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_HARDWARE,), run=run_list,
        technical="/sys/class/drm", keywords=("gpu", "graphics", "video", "driver", "nvidia", "amd", "intel")))
    reg.register(Operation(
        id="gpu.nvidia_status", title="NVIDIA Driver & GPU Status", category=Category.GRAPHICS,
        summary="Shows the NVIDIA driver version, and your NVIDIA card's temperature, load, video memory "
                "and power use.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_HARDWARE,), run=run_nvidia,
        technical="nvidia-smi " + " ".join(NVIDIA_ARGS),
        keywords=("nvidia", "gpu", "driver", "vram", "temperature", "nvidia-smi")))
