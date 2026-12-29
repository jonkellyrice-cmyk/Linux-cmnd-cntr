"""Hardware: processor, memory, temperatures, USB devices. All read-only."""
from __future__ import annotations

from lcc.backends.procfs import FileSource
from lcc.core.model import Effect, Gauge, KeyValue, Result, RiskLevel, Status, Table, worst
from lcc.core.registry import Category, Operation, Registry
from lcc.operations._common import human_bytes, percent

# ---------------------------------------------------------------- CPU


def parse_cpuinfo(text: str) -> Result:
    blocks = [b for b in text.strip().split("\n\n") if b.strip()]
    if not blocks:
        raise ValueError("empty cpuinfo")
    procs = []
    for b in blocks:
        d = {}
        for line in b.splitlines():
            k, _, v = line.partition(":")
            d[k.strip()] = v.strip()
        procs.append(d)
    # On ARM a last block (Hardware, Revision, Serial) describes the board, not a processor.
    extra = {k: v for p in procs if "processor" not in p for k, v in p.items()}
    procs = [p for p in procs if "processor" in p] or procs
    first = procs[0]
    model = (first.get("model name") or first.get("Model") or extra.get("Model") or first.get("Hardware")
             or extra.get("Hardware") or "Unknown processor")
    sockets = {p.get("physical id", "0") for p in procs}
    cores = {(p.get("physical id", "0"), p.get("core id", str(i))) for i, p in enumerate(procs)}
    pairs = [
        ("Processor", model),
        ("Manufacturer", {"GenuineIntel": "Intel", "AuthenticAMD": "AMD"}.get(first.get("vendor_id", ""),
                                                                           first.get("vendor_id", "—") or "—")),
        ("Physical cores", str(len(cores))),
        ("Threads (logical processors)", str(len(procs))),
    ]
    if len(sockets) > 1:
        pairs.append(("Processor sockets", str(len(sockets))))
    flags = first.get("flags", "").split()
    if flags:
        virt = "Supported" if ("vmx" in flags or "svm" in flags) else "Not reported"
        pairs.append(("Hardware virtualization", virt))
    return Result(Status.OK, model, (KeyValue("Processor", tuple(pairs)),))


def run_cpu(_params, ctx) -> Result:
    text = ctx.files.read("proc/cpuinfo")
    if not text:
        return Result(Status.UNSUPPORTED, "Processor information is not available.")
    r = parse_cpuinfo(text)
    mhz = ctx.files.read_strip("sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq")
    sections = r.sections
    if mhz and mhz.isdigit():
        kv = sections[0]
        sections = (KeyValue(kv.title, kv.pairs + (("Maximum speed", f"{int(mhz) / 1e6:.2f} GHz"),)),)
    return Result(r.status, r.summary, sections, technical="read /proc/cpuinfo and cpufreq in /sys")


# ---------------------------------------------------------------- memory


def parse_meminfo(text: str) -> Result:
    vals = {}
    for line in text.splitlines():
        k, _, v = line.partition(":")
        parts = v.split()
        if parts and parts[0].isdigit():
            vals[k.strip()] = int(parts[0]) * 1024  # kB -> bytes
    total = vals["MemTotal"]
    avail = vals.get("MemAvailable", vals.get("MemFree", 0))
    used = total - avail
    frac = used / total if total else 0.0
    st = Status.WARNING if frac >= 0.9 else Status.OK
    swap_total, swap_free = vals.get("SwapTotal", 0), vals.get("SwapFree", 0)
    sections = [Gauge("Memory (RAM)", f"{human_bytes(used, True)} used of {human_bytes(total, True)}", frac, st)]
    if swap_total:
        sfrac = (swap_total - swap_free) / swap_total
        sections.append(Gauge("Swap", f"{human_bytes(swap_total - swap_free, True)} used of "
                                      f"{human_bytes(swap_total, True)}", sfrac, Status.OK))
    sections.append(KeyValue("Details", (
        ("Installed (usable)", human_bytes(total, True)),
        ("In use", f"{human_bytes(used, True)} ({percent(frac)})"),
        ("Available", human_bytes(avail, True)),
        ("Cached files (freed automatically when needed)", human_bytes(vals.get("Cached", 0), True)),
        ("Swap", human_bytes(swap_total, True) if swap_total else "None"),
    )))
    summary = "Memory use is high; programs may slow down." if st is Status.WARNING else \
        f"{percent(frac)} of memory in use."
    return Result(st, summary, tuple(sections))


def run_memory(_params, ctx) -> Result:
    text = ctx.files.read("proc/meminfo")
    if not text:
        return Result(Status.UNSUPPORTED, "Memory information is not available.")
    r = parse_meminfo(text)
    return Result(r.status, r.summary, r.sections, technical="read /proc/meminfo")


# ---------------------------------------------------------------- temperatures

_SENSOR_NAMES = {
    "k10temp": "AMD processor", "zenpower": "AMD processor", "coretemp": "Intel processor",
    "amdgpu": "AMD graphics", "nvme": "NVMe drive", "drivetemp": "Drive", "acpitz": "Motherboard (ACPI)",
    "iwlwifi_1": "Wi-Fi adapter", "nouveau": "NVIDIA graphics (nouveau)",
}


def read_hwmon(files: FileSource) -> list[tuple[str, str, float, float | None]]:
    """Return (sensor, label, celsius, critical-or-None) for every temperature input."""
    out = []
    for hw in files.listdir("sys/class/hwmon"):
        base = f"sys/class/hwmon/{hw}"
        chip = files.read_strip(f"{base}/name") or hw
        for entry in files.listdir(base):
            if not (entry.startswith("temp") and entry.endswith("_input")):
                continue
            stem = entry[: -len("_input")]
            raw = files.read_strip(f"{base}/{entry}")
            if not raw or not raw.lstrip("-").isdigit():
                continue
            label = files.read_strip(f"{base}/{stem}_label") or stem
            crit_raw = files.read_strip(f"{base}/{stem}_crit")
            crit = int(crit_raw) / 1000 if crit_raw and crit_raw.lstrip("-").isdigit() else None
            out.append((chip, label, int(raw) / 1000, crit))
    return out


def build_temperatures(readings: list[tuple[str, str, float, float | None]]) -> Result:
    if not readings:
        return Result(Status.UNSUPPORTED, "No temperature sensors were found.")
    rows, statuses = [], []
    for chip, label, c, crit in readings:
        if crit and crit > 0 and c >= crit - 5:
            st = Status.FAILED
        elif c >= 90 or (crit and crit > 0 and c >= crit - 15):
            st = Status.WARNING
        else:
            st = Status.OK
        statuses.append(st)
        rows.append((_SENSOR_NAMES.get(chip, chip), label, f"{c:.0f} °C", f"{crit:.0f} °C" if crit else "—"))
    overall = worst(*statuses)
    hot = "; ".join(f"{r[0]} ({r[1]}) at {r[2]}" for r, s in zip(rows, statuses) if s is overall)
    summary = {Status.OK: "All temperatures are within normal range.",
               Status.WARNING: f"Running hot: {hot}.",
               Status.FAILED: f"Close to its critical temperature: {hot}."}[overall]
    return Result(overall, summary, (Table("Temperatures", ("Component", "Sensor", "Now", "Critical at"),
                                            tuple(rows), tuple(statuses)),))


def run_temperatures(_params, ctx) -> Result:
    r = build_temperatures(read_hwmon(ctx.files))
    return Result(r.status, r.summary, r.sections, technical="read /sys/class/hwmon/*/temp*_input")


# ---------------------------------------------------------------- USB


def read_usb(files: FileSource) -> list[tuple[str, str, str, str, str]]:
    out = []
    for dev in files.listdir("sys/bus/usb/devices"):
        if ":" in dev:  # interfaces, not devices
            continue
        base = f"sys/bus/usb/devices/{dev}"
        vid, pid = files.read_strip(f"{base}/idVendor"), files.read_strip(f"{base}/idProduct")
        if not vid:
            continue
        product = files.read_strip(f"{base}/product") or "Unknown device"
        maker = files.read_strip(f"{base}/manufacturer") or "—"
        speed = files.read_strip(f"{base}/speed")
        out.append((dev, product, maker, f"{vid}:{pid}", speed or ""))
    return out


def build_usb(devices) -> Result:
    rows = []
    hubs = 0
    for port, product, maker, ids, speed in devices:
        if port.startswith("usb"):  # root hubs built into the computer
            hubs += 1
            continue
        speed_txt = {"1.5": "USB 1 (low)", "12": "USB 1", "480": "USB 2", "5000": "USB 3",
                     "10000": "USB 3 (10 Gb/s)", "20000": "USB 3 (20 Gb/s)"}.get(speed, speed or "—")
        rows.append((product, maker, speed_txt, port, ids))
    summary = f"{len(rows)} USB device{'s' if len(rows) != 1 else ''} connected."
    return Result(Status.OK, summary,
                  (Table("USB devices", ("Device", "Manufacturer", "Speed", "Port", "ID"), tuple(rows)),))


def run_usb(_params, ctx) -> Result:
    devices = read_usb(ctx.files)
    if not devices:
        return Result(Status.UNSUPPORTED, "USB information is not available.")
    r = build_usb(devices)
    return Result(r.status, r.summary, r.sections, technical="read /sys/bus/usb/devices")


# ---------------------------------------------------------------- registration

def register(reg: Registry) -> None:
    reg.register(Operation(
        id="hardware.cpu", title="Identify Processor", category=Category.HARDWARE,
        summary="Shows which processor (CPU) your computer has, how many cores it has and its top speed.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_HARDWARE,), run=run_cpu,
        technical="/proc/cpuinfo", keywords=("cpu", "processor", "cores", "lscpu")))
    reg.register(Operation(
        id="hardware.memory", title="Show Memory Usage", category=Category.HARDWARE,
        summary="Shows how much memory (RAM) is installed, in use and available.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SYSTEM_STATE,), run=run_memory,
        technical="/proc/meminfo", keywords=("ram", "memory", "swap", "free")))
    reg.register(Operation(
        id="hardware.temperatures", title="Show Temperatures", category=Category.HARDWARE,
        summary="Shows the temperature of your processor, graphics card, drives and other components that "
                "have sensors.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_HARDWARE,), run=run_temperatures,
        technical="/sys/class/hwmon", keywords=("temperature", "heat", "sensors", "hot", "fan")))
    reg.register(Operation(
        id="hardware.usb", title="Show USB Devices", category=Category.HARDWARE,
        summary="Lists the devices plugged into your USB ports, such as controllers, keyboards and drives.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_HARDWARE,), run=run_usb,
        technical="/sys/bus/usb/devices", keywords=("usb", "lsusb", "controller", "gamepad", "devices")))
