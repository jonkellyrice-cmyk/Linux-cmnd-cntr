"""System: about, uptime, deployments, recent warnings, failed services. Read-only."""
from __future__ import annotations

import datetime as dt
import json
import os

from lcc.backends.dbus import DBusUnavailable
from lcc.core.model import Effect, KeyValue, Result, RiskLevel, Status, Table
from lcc.core.params import SYSTEMD_UNIT, Identifier, ParamError, ParamSchema
from lcc.core.registry import Category, Operation, Registry
from lcc.operations._common import dbus_unavailable, human_bytes, human_duration, run_program
from lcc.platform.detect import parse_os_release
from lcc.platform.profiles import Family, not_image_based_message, profile_for

# ---------------------------------------------------------------- about


def build_about(os_release: dict, kernel: str, hostname: str, desktop: str, atomic: bool,
                mem_total: int | None, family_label: str = "") -> Result:
    name = os_release.get("PRETTY_NAME") or os_release.get("NAME") or "Unknown Linux"
    pairs = [
        ("Operating system", name),
        ("Edition", os_release.get("VARIANT") or os_release.get("VARIANT_ID") or "—"),
        ("Version", os_release.get("VERSION_ID") or os_release.get("VERSION") or "—"),
        ("Update style", "Image-based (atomic): updates install as a whole and can be rolled back"
         if atomic else "Package-based"),
        ("System family", family_label or "—"),
        ("Desktop", desktop or "—"),
        ("Linux kernel", kernel or "—"),
        ("Computer name", hostname or "—"),
    ]
    if mem_total:
        pairs.append(("Memory", human_bytes(mem_total, True)))
    if os_release.get("HOME_URL"):
        pairs.append(("Website", os_release["HOME_URL"]))
    return Result(Status.OK, name, (KeyValue("This computer", tuple(pairs)),))


def run_about(_params, ctx) -> Result:
    rel = parse_os_release(ctx.files.read("etc/os-release") or ctx.files.read("usr/lib/os-release"))
    u = os.uname()
    mem = None
    for line in (ctx.files.read("proc/meminfo") or "").splitlines():
        if line.startswith("MemTotal:"):
            mem = int(line.split()[1]) * 1024
    profile = ctx.platform.profile
    label = profile.label + (" (the reference platform)" if profile.reference else "")
    r = build_about(rel, u.release, u.nodename, ctx.platform.desktop, ctx.platform.is_atomic, mem, label)
    return Result(r.status, r.summary, r.sections, technical="/etc/os-release, uname(), /proc/meminfo")


# ---------------------------------------------------------------- uptime


def build_uptime(uptime_text: str, now: dt.datetime) -> Result:
    secs = float(uptime_text.split()[0])
    booted = now - dt.timedelta(seconds=secs)
    st = Status.OK
    summary = f"Running for {human_duration(secs)}."
    if secs > 30 * 86400:
        st = Status.WARNING
        summary += " Restarting occasionally lets installed updates take effect."
    return Result(st, summary, (KeyValue("Uptime", (("Running for", human_duration(secs)),
                                                   ("Started", booted.strftime("%A %d %B %Y, %H:%M")))),))


def run_uptime(_params, ctx) -> Result:
    text = ctx.files.read("proc/uptime")
    if not text:
        return Result(Status.UNSUPPORTED, "Uptime is not available.")
    r = build_uptime(text, dt.datetime.now())
    return Result(r.status, r.summary, r.sections, technical="read /proc/uptime")


# ---------------------------------------------------------------- deployments

RPM_OSTREE_ARGS = ("status", "--json")


def _image(dep: dict) -> str:
    ref = dep.get("container-image-reference") or dep.get("origin") or "—"
    # "ostree-image-signed:docker://ghcr.io/ublue-os/bazzite-nvidia:stable" -> "ghcr.io/ublue-os/bazzite-nvidia:stable"
    # "ostree-unverified-registry:ghcr.io/ublue-os/bazzite:stable" -> "ghcr.io/ublue-os/bazzite:stable"
    if "://" in ref:
        return ref.split("://", 1)[1]
    head, sep, rest = ref.partition(":")
    return rest if sep and head.startswith("ostree-") else ref


def parse_rpm_ostree(text: str) -> Result:
    data = json.loads(text)
    deps = data.get("deployments", [])
    if not deps:
        return Result(Status.UNKNOWN, "No system versions were reported.")
    rows = []
    booted = None
    for d in deps:
        when = dt.datetime.fromtimestamp(d["timestamp"]).strftime("%d %b %Y") if d.get("timestamp") else "—"
        if d.get("booted"):
            role, booted = "Running now", d
        elif d.get("staged"):
            role = "Installed, starts after restart"
        else:
            role = "Previous (can roll back to this)"
        flags = []
        if d.get("pinned"):
            flags.append("kept permanently")
        if d.get("requested-packages") or d.get("packages"):
            flags.append(f"{len(d.get('requested-packages') or d.get('packages'))} added package(s)")
        rows.append((role, d.get("version") or "—", when, _image(d), ", ".join(flags) or "—"))
    summary = f"Running {booted.get('version', 'unknown version')}." if booted else "Running system version unknown."
    staged = any(d.get("staged") for d in deps)
    if staged:
        summary += " An update is installed and will be used after the next restart."
    cu = data.get("cached-update")
    pairs = [("Update downloaded and waiting", "Yes" if staged else "No")]
    if cu:
        pairs.append(("Newer version available", cu.get("version") or "Yes"))
    return Result(Status.OK, summary, (Table("System versions", ("Role", "Version", "Built", "Image", "Notes"),
                                             tuple(rows)), KeyValue("Updates", tuple(pairs))))


def image_only(ctx) -> Result | None:
    """Phase 6: rpm-ostree operations run only on Bazzite and Fedora Atomic. Elsewhere (or if
    the platform is unknown) they are refused with a plain reason, before any program runs."""
    profile = profile_for(getattr(getattr(ctx, "platform", None), "family", Family.OTHER))
    return None if profile.image_based else Result(Status.UNSUPPORTED, not_image_based_message(profile))


def run_deployments(_params, ctx) -> Result:
    if (no := image_only(ctx)) is not None:
        return no
    return run_program(ctx, "rpm-ostree", RPM_OSTREE_ARGS, lambda r: parse_rpm_ostree(r.stdout), timeout=30)


# ---------------------------------------------------------------- recent warnings

# No --quiet: without it journalctl says (on stderr) when it cannot read the system journal.
JOURNAL_ARGS = ("--boot", "--priority=warning", "--output=json", "--lines=200", "--no-pager")
LIMITED_JOURNAL = "not seeing messages from other users and the system"
LIMITED_NOTE = ("Only your own messages could be read: your account is not allowed to read the "
                "system's log, so this says nothing about the system.")
_PRIORITY = {0: "Emergency", 1: "Alert", 2: "Critical", 3: "Error", 4: "Warning"}


def _msg(value) -> str:
    if value is None:  # journalctl leaves out fields over 4096 bytes unless asked for --all
        return "(message too long to show)"
    if isinstance(value, list):
        if all(isinstance(v, str) for v in value):  # the field was set more than once
            return " / ".join(value)
        try:  # journal stores non-UTF-8 messages as byte arrays
            return bytes(value).decode("utf-8", "replace")
        except (TypeError, ValueError):
            return "(unreadable message)"
    return str(value)


def _when(entry) -> str:
    """Day and time: the computer may have been running for days."""
    ts = int(entry.get("__REALTIME_TIMESTAMP", 0)) / 1e6
    return dt.datetime.fromtimestamp(ts).strftime("%a %d %b %H:%M:%S") if ts else "—"


def limited(result: Result, stderr: str) -> Result:
    """journalctl reads only the user's own journal: an empty or clean result means nothing."""
    if LIMITED_JOURNAL not in stderr:
        return result
    status = Status.UNKNOWN if result.status is Status.OK else result.status
    return Result(status, f"{LIMITED_NOTE} {result.summary}", result.sections)


def parse_journal(text: str) -> Result:
    rows, statuses = [], []
    errors = 0
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("-- "):  # "-- No entries --" (printed without --quiet)
            continue
        e = json.loads(line)
        prio = int(e.get("PRIORITY", 4))
        when = _when(e)
        comp = e.get("SYSLOG_IDENTIFIER") or e.get("_COMM") or e.get("_SYSTEMD_UNIT") or "system"
        msg = _msg(e.get("MESSAGE", "")).strip().replace("\n", " ")
        if len(msg) > 300:
            msg = msg[:297] + "…"
        rows.append((when, _PRIORITY.get(prio, str(prio)), str(comp), msg))
        is_err = prio <= 3
        errors += is_err
        statuses.append(Status.FAILED if is_err else Status.WARNING)
    rows.reverse()
    statuses.reverse()  # newest first
    if not rows:
        return Result(Status.OK, "No warnings or errors since the computer started.")
    summary = f"{len(rows)} warning/error message(s) since the computer started"
    summary += f", {errors} of them errors." if errors else "."
    summary += " Many warnings are harmless; look for repeated ones or ones that match a problem you see."
    return Result(Status.WARNING if errors else Status.OK, summary,
                  (Table("Recent warnings (newest first)", ("Time", "Severity", "Component", "Message"),
                         tuple(rows), tuple(statuses)),))


def run_recent_warnings(_params, ctx) -> Result:
    return run_program(ctx, "journalctl", JOURNAL_ARGS, lambda r: limited(parse_journal(r.stdout), r.stderr),
                       timeout=20)


# ---------------------------------------------------------------- failed services

SYSTEMD = "org.freedesktop.systemd1"


def build_failed_units(units) -> Result:
    rows = [(u[0], u[1], u[4]) for u in units]
    rows.sort()
    if not rows:
        return Result(Status.OK, "No system services or other units have failed.")
    return Result(Status.WARNING, f"{len(rows)} system service(s) or other unit(s) have failed.",
                  (Table("Failed services and units", ("Unit", "Description", "State"), tuple(rows),
                         tuple(Status.FAILED for _ in rows)),))


def run_services_failed(_params, ctx) -> Result:
    technical = "D-Bus: org.freedesktop.systemd1 Manager.ListUnitsFiltered(['failed'])"
    try:
        body = ctx.system_bus.call(SYSTEMD, "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager",
                                   "ListUnitsFiltered", "as", (["failed"],))
    except DBusUnavailable as exc:
        return dbus_unavailable(exc, "The service manager (systemd)", technical)
    r = build_failed_units(body[0])
    return Result(r.status, r.summary, r.sections, technical=technical)


# ---------------------------------------------------------------- logs for one service (Phase 2)

_ALL_PRIORITIES = {**_PRIORITY, 5: "Notice", 6: "Info", 7: "Debug"}
SERVICE_LOG_ARGS = ("--boot", "--output=json", "--lines=200", "--no-pager")
SERVICE_PARAMS = ParamSchema((Identifier("unit", "Service", SYSTEMD_UNIT),))
MAX_LISTED_SERVICES = 1000


def service_log_args(unit: str) -> tuple[str, ...]:
    # "--unit=" keeps the value attached to its option, so it can never be read as another option.
    return ("--unit=" + unit,) + SERVICE_LOG_ARGS


def build_service_choices(units) -> list[tuple[str, str]]:
    """(name, "name — description") for each loaded .service unit, sorted by name."""

    out = {}
    for u in units:
        name, desc = str(u[0]), str(u[1])
        if not name.endswith(".service"):
            continue
        try:  # offer only names the run will accept
            SERVICE_PARAMS.validate({"unit": name})
        except ParamError:
            continue
        out[name] = f"{name} — {desc}" if desc else name
    return sorted(out.items())[:MAX_LISTED_SERVICES]


def service_choices(ctx) -> dict:
    body = ctx.system_bus.call(SYSTEMD, "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager",
                               "ListUnits")
    return {"unit": build_service_choices(body[0])}


def parse_service_journal(unit: str, text: str) -> Result:
    rows, statuses = [], []
    problems = 0
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("-- "):  # "-- No entries --" (printed without --quiet)
            continue
        e = json.loads(line)
        prio = int(e.get("PRIORITY", 6))
        when = _when(e)
        msg = _msg(e.get("MESSAGE", "")).strip().replace("\n", " ")
        if len(msg) > 300:
            msg = msg[:297] + "…"
        rows.append((when, _ALL_PRIORITIES.get(prio, str(prio)), msg))
        status = Status.FAILED if prio <= 3 else Status.WARNING if prio == 4 else Status.OK
        problems += status is not Status.OK
        statuses.append(status)
    rows.reverse()
    statuses.reverse()  # newest first
    if not rows:
        return Result(Status.OK, f"{unit} has logged nothing since the computer started.")
    summary = f"{len(rows)} message(s) from {unit} since the computer started"
    summary += f", {problems} of them warnings or errors." if problems else "."
    return Result(Status.WARNING if any(s is Status.FAILED for s in statuses) else Status.OK, summary,
                  (Table(f"Messages from {unit} (newest first)", ("Time", "Severity", "Message"),
                         tuple(rows), tuple(statuses)),))


def run_service_logs(params, ctx) -> Result:
    unit = params["unit"]
    return run_program(ctx, "journalctl", service_log_args(unit), lambda r: limited(parse_service_journal(unit, r.stdout), r.stderr),
                       timeout=20)


def register_phase2(reg: Registry) -> None:
    reg.register(Operation(
        id="system.service_logs", title="Show Logs for a Service", category=Category.SYSTEM,
        summary="Choose a background service and see what it has logged since the computer started (newest first).",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_LOGS,), run=run_service_logs, timeout_s=25,
        params=SERVICE_PARAMS, choices=service_choices,
        technical="journalctl --unit=<service> " + " ".join(SERVICE_LOG_ARGS) + "; list from systemd over D-Bus",
        keywords=("log", "journal", "service", "systemctl", "daemon", "status")))


def register(reg: Registry) -> None:
    reg.register(Operation(
        id="system.about", title="About This Computer", category=Category.SYSTEM,
        summary="Shows which Linux system and version you are running, the desktop, and the computer's name.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SYSTEM_STATE,), run=run_about,
        technical="/etc/os-release, uname()", keywords=("version", "os", "winver", "kernel", "bazzite", "about")))
    reg.register(Operation(
        id="system.uptime", title="Show Uptime", category=Category.SYSTEM,
        summary="Shows how long the computer has been running since it was last started.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SYSTEM_STATE,), run=run_uptime,
        technical="/proc/uptime", keywords=("uptime", "boot", "restart")))
    reg.register(Operation(
        id="system.deployments", title="Show System Versions", category=Category.SYSTEM,
        summary="Shows the system version you are running, any update waiting for a restart, and the previous "
                "version you can roll back to.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SYSTEM_STATE,), run=run_deployments, timeout_s=35,
        technical="rpm-ostree " + " ".join(RPM_OSTREE_ARGS),
        keywords=("rpm-ostree", "deployment", "rollback", "image", "update", "version")))
    reg.register(Operation(
        id="system.recent_warnings", title="Show Recent Warnings", category=Category.SYSTEM,
        summary="Shows warnings and errors the system has logged since it was last started (newest first).",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_LOGS,), run=run_recent_warnings, timeout_s=25,
        technical="journalctl " + " ".join(JOURNAL_ARGS),
        keywords=("log", "journal", "errors", "event viewer", "warnings")))
    reg.register(Operation(
        id="system.services_failed", title="Show Failed Services", category=Category.SYSTEM,
        summary="Lists background system services that tried to start and failed.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SYSTEM_STATE,), run=run_services_failed,
        technical="systemd over D-Bus", keywords=("service", "systemctl", "failed", "daemon")))
    register_phase2(reg)
