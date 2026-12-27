"""Phase 7: the self-test's checks, run in the order they depend on each other:

1. the app itself (libraries, catalogue, activity log),
2. this computer's connections (system bus, systemd, Polkit, the programs the app uses, gamepad),
3. every read-only operation, run for real through OperationService,
4. the read-only preview of every operation that changes something (never the change itself),
5. the safety rules (nothing destructive on, changes refused without confirmation).

Nothing here changes the computer. Changing operations only get OperationService.check_preview,
which makes no confirmation token. The only thing written is the app's own activity log, which
records the refusals in step 5, and the saved report.
"""
from __future__ import annotations

import getpass
import importlib
import os
import sys
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Callable

from lcc import __version__
from lcc.core.model import RiskLevel, Status
from lcc.core.params import first_values
from lcc.core.audit import NullAuditLog
from lcc.core.registry import Registry
from lcc.core.service import DESTRUCTIVE_APPROVED, MAX_ENABLED_RISK, OperationRefused
from lcc.selftest.report import FAILED, NOT_HERE, SKIPPED, UNKNOWN, WARN, WORKS, Check, Report

OUTCOME = {Status.OK: WORKS, Status.WARNING: WARN, Status.FAILED: FAILED, Status.UNKNOWN: UNKNOWN,
           Status.UNSUPPORTED: NOT_HERE}
POLKIT_ACTION_FILE = "usr/share/polkit-1/actions/io.github.jonkellyrice.LinuxCommandCenter.policy"
ALWAYS_NEEDED = ("lsblk", "lscpu", "ip", "journalctl")


@dataclass(frozen=True)
class Step:
    section: str
    name: str
    run: Callable[[], tuple[str, str, str]]  # -> (outcome, why, detail)


# Summaries that mean the preview itself broke, not that it declined for a reason (lcc.operations._common,
# OperationService.check_preview). Any other failed preview is a reasoned "not now", e.g. nothing to roll back.
BROKEN = ("reported an error", "did not answer", "misconfigured", "could not be made", "No preview",
          "could not be understood")


def preview_outcome(status: Status, summary: str, target: str) -> str:
    """Pure: how a preview counts in the report."""
    if status is Status.UNSUPPORTED:
        return NOT_HERE
    if status is Status.UNKNOWN:
        return UNKNOWN
    if status is Status.FAILED:
        return FAILED if any(b in summary for b in BROKEN) else WARN
    if target.startswith("could not"):
        return FAILED
    return WARN if "changed" in target else WORKS


def refusal_gate(reason: str) -> str:
    """Which of the service's rules refused a run (pure)."""
    if "needs to be previewed and confirmed first" in reason:
        return "confirmation"
    if "does not allow" in reason:
        return "session"
    return "other"


def safety_summary(total: int, by_gate: dict[str, list[str]]) -> str:
    parts = []
    if by_gate["confirmation"]:
        parts.append(f"{len(by_gate['confirmation'])} because they had no preview and confirmation")
    if by_gate["session"]:
        parts.append(f"{len(by_gate['session'])} because this session does not allow them "
                     "(the confirmation rule was not reached; open Maintenance or Advanced Mode to check it)")
    if by_gate["other"]:
        parts.append(f"{len(by_gate['other'])} for another reason ({', '.join(by_gate['other'])})")
    return f"All {total} changing operations were refused when asked to run: " + "; ".join(parts) + "."


def _detail(result) -> str:
    """For problems: the result's own explanation lines, the technical details, and a program's
    error output. A program's ordinary output (disk serials, log lines, file names) is left out:
    the operation itself shows it in the app."""
    lines = []
    for section in result.sections:
        for key, value in getattr(section, "pairs", ()) or ():
            lines.append(f"{key}: {value}")
    error_output = result.raw_output if result.status is Status.FAILED else ""
    left_out = "(The program's output is left out of the report; run the operation in the app to see it.)"
    note = left_out if result.raw_output and not error_output else ""
    return "\n".join(x for x in ("\n".join(lines), result.technical, error_output, note) if x)


def _first_choices(service, op) -> tuple[dict | None, str]:
    """Parameters for an operation: the first value offered for each list, or why there are none."""
    if not op.params.params:
        return {}, ""
    options, message = service.options(op.id)
    params, missing = first_values(op.params, options)
    if params is None:
        return None, message or f"No “{missing}” to choose from on this computer."
    return params, ""


# ---------------------------------------------------------------- step builders

def app_steps(registry) -> list[Step]:
    def libraries():
        found, missing = [], []
        for module, label in (("psutil", "psutil"), ("jeepney", "jeepney"), ("PySide6", "PySide6")):
            try:
                found.append(f"{label} {getattr(importlib.import_module(module), '__version__', '?')}")
            except ImportError:
                missing.append(label)
        why = f"Python {sys.version.split()[0]}; " + ", ".join(found)
        if missing:
            return FAILED, why + f". Missing: {', '.join(missing)}.", ""
        return WORKS, why, ""

    def catalogue():
        ops = registry.all()
        levels = {lvl: sum(1 for o in ops if o.risk is lvl) for lvl in RiskLevel}
        return WORKS, f"{len(ops)} operations: " + ", ".join(f"{n} {lvl.label.lower()}" for lvl, n in levels.items() if n), ""

    def activity_log():
        from lcc.core.audit import default_audit_path
        folder = default_audit_path().parent
        probe = folder
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        if os.access(probe, os.W_OK):
            return WORKS, "The activity log folder can be written.", ""
        return FAILED, "The activity log folder cannot be written, so changes would not be recorded.", str(folder)

    return [Step("The app", "Libraries", libraries), Step("The app", "Operation catalogue", catalogue),
            Step("The app", "Activity log", activity_log)]


def connection_steps(context, gamepad_probe) -> list[Step]:
    section = "Connections to the system"
    steps = []

    def systemd():
        version = context.system_bus.get_property("org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                                                  "org.freedesktop.systemd1.Manager", "Version")
        return WORKS, f"System bus reached; systemd {version}.", ""

    def polkit():
        where = ("org.freedesktop.PolicyKit1", "/org/freedesktop/PolicyKit1/Authority",
                 "org.freedesktop.PolicyKit1.Authority")  # read-only properties, through the read-only client
        name = context.system_bus.get_property(*where, "BackendName")
        version = context.system_bus.get_property(*where, "BackendVersion")
        return WORKS, f"Polkit answers ({name} {version}).", ""

    def safeguard_rule():
        if context.files.read(POLKIT_ACTION_FILE) is None:
            return NOT_HERE, ("The app's own permission rule for destructive operations is not installed. "
                              "Expected for now: none exist, and they would be refused."), ""
        return WORKS, "The app's permission rule for destructive operations is installed.", ""

    steps += [Step(section, "System bus and systemd", _guard(systemd)),
              Step(section, "Permission service (Polkit)", _guard(polkit)),
              Step(section, "Permission rule for destructive operations", safeguard_rule)]

    profile = context.platform.profile
    expected = set(ALWAYS_NEEDED)
    if profile.image_based:
        expected |= {"rpm-ostree", "flatpak"}
    if getattr(context.platform, "has_nvidia", False):
        expected.add("nvidia-smi")
    from lcc.backends.exec import ALLOWED_PROGRAMS

    for name in ALLOWED_PROGRAMS:
        def program(name=name):
            if context.executor.available(name):
                return WORKS, f"{name} was found.", ""
            if name in expected:
                return FAILED, f"{name} was not found, but this computer ({profile.label}) should have it.", ""
            from lcc.operations import packages
            hint = (f" (package {packages.INSTALL_PACKAGE})"
                    if name == packages.PROGRAM and profile.system_updates == "packagekit" else "")
            return NOT_HERE, f"{name} is not installed{hint}; the operations that use it say so.", ""
        steps.append(Step(section, f"Program: {name}", program))

    def gamepad():
        if gamepad_probe is None:
            return SKIPPED, "Not checked from here.", ""
        loaded, connected, why = gamepad_probe()
        if not loaded:
            return NOT_HERE, f"Gamepad support is off: {why}", ""
        return WORKS, f"Gamepad support is on; {connected} controller(s) connected.", ""
    steps.append(Step(section, "Gamepad support", _guard(gamepad)))
    return steps


def read_only_steps(registry, service) -> list[Step]:
    steps = []
    for op in registry.all():
        if op.risk is not RiskLevel.READ_ONLY:
            continue

        def check(op=op):
            params, why = _first_choices(service, op)
            if params is None:
                return NOT_HERE, why, ""
            result, _receipt = service.run(op.id, params)
            return OUTCOME[result.status], result.summary, _detail(result)
        steps.append(Step(f"Read-only operations: {op.category.value}", op.title, _guard(check)))
    return steps


def preview_steps(registry, service) -> list[Step]:
    steps = []
    for op in registry.all():
        if not RiskLevel.LOW <= op.risk <= MAX_ENABLED_RISK:
            continue

        def check(op=op):
            if op.preview is None:
                return SKIPPED, "It changes something and has no preview, so the self-test does not run it.", ""
            result, target = service.check_preview(op.id)
            outcome = preview_outcome(result.status, result.summary, target)
            return outcome, f"Preview: {result.summary} Target check: {target}.", _detail(result)
        steps.append(Step(f"Previews of changes ({op.risk.label})", op.title, _guard(check)))
    return steps


def safety_steps(registry, service) -> list[Step]:
    section = "Safety rules"

    def nothing_destructive():
        ops = [o.id for o in registry.all() if o.risk >= RiskLevel.DESTRUCTIVE]
        if DESTRUCTIVE_APPROVED or ops or MAX_ENABLED_RISK > RiskLevel.HIGH:
            return FAILED, f"Something destructive is switched on: {sorted(DESTRUCTIVE_APPROVED) + ops}", ""
        return WORKS, "No destructive operation exists or is approved; the app's limit is High.", ""

    def refused_without_confirmation():
        # Moderate and high operations only: a low one is allowed to run without a confirmation,
        # so asking would really run it. The first value offered is passed for each list, so a
        # missing value is not what refuses it.
        # The same rules are asked about copies of the operations whose run does nothing, in a
        # service with this session's limit: if a gate were broken, nothing would be changed.
        changing = [o for o in registry.all() if o.risk >= RiskLevel.MODERATE]
        by_gate = {"confirmation": [], "session": [], "other": []}
        ran: list[str] = []
        stubs = Registry()
        for op in changing:
            stubs.register(replace(op, run=lambda _p, _c, _id=op.id: ran.append(_id)))
        sandbox = type(service)(stubs, service.context, NullAuditLog(), max_risk=service.max_risk)
        try:
            for op in changing:
                try:
                    params, _why = _first_choices(service, op)
                except OperationRefused:
                    params = None
                try:
                    sandbox.run(op.id, params or {})
                except OperationRefused as exc:
                    by_gate[refusal_gate(str(exc))].append(op.title)
                    continue
                return (FAILED, f"“{op.title}” was not refused without a preview and confirmation "
                        "(checked on a copy that changes nothing, so nothing was changed).", "")
        finally:
            sandbox.shutdown()
        return WORKS, safety_summary(len(changing), by_gate), ""

    return [Step(section, "Nothing destructive is switched on", nothing_destructive),
            Step(section, "Changes need a confirmation", refused_without_confirmation)]


def _guard(fn):
    def run():
        try:
            return fn()
        except OperationRefused as exc:
            return SKIPPED, f"Not allowed here: {exc}", ""
        except Exception as exc:  # noqa: BLE001 - a broken check is a finding, not a crash
            text = str(exc).strip()
            why = (text[:1].upper() + text[1:] + ".") if text else f"The check itself failed ({type(exc).__name__})."
            return FAILED, why, f"{type(exc).__name__}: {exc}"
    return run


# ---------------------------------------------------------------- composition

def build_plan(registry, service, context, gamepad_probe=None) -> list[Step]:
    return (app_steps(registry) + connection_steps(context, gamepad_probe) + read_only_steps(registry, service)
            + preview_steps(registry, service) + safety_steps(registry, service))


def facts(context, service) -> list[tuple[str, str]]:
    p = context.platform
    profile = p.profile
    out = [("App version", __version__),
           ("System", p.description),
           ("System family", profile.label + (" (the reference platform)" if profile.reference else "")),
           ("Desktop", p.desktop or "—"),
           ("Session type", os.environ.get("XDG_SESSION_TYPE", "—")),
           ("Linux kernel", os.uname().release),
           ("NVIDIA driver", "Yes" if p.has_nvidia else "No"),
           ("Running inside Flatpak", "Yes" if p.in_flatpak else "No"),
           ("App mode", {RiskLevel.HIGH: "Advanced Mode", RiskLevel.MODERATE: "Maintenance on"}
            .get(service.max_risk, "Read-only"))]
    try:
        import psutil
        out.append(("App memory use", f"{psutil.Process().memory_info().rss / 2**20:.0f} MiB"))
    except Exception:  # noqa: BLE001
        pass
    return out


def personal_values(platform=None) -> dict[str, str]:
    """Values the report hides: home folder, user name, the account's real name, computer name,
    its domain and the DNS search domains. A computer
    name that is just the system's name (Fedora's default host name is "fedora") is kept, or
    "Fedora Linux" itself would be hidden."""
    out = {}
    home = os.path.expanduser("~")
    if home not in ("/", "~"):
        out[home] = "~"
    try:
        out[getpass.getuser()] = "[user]"
    except Exception:  # noqa: BLE001
        pass
    system_words = set()
    if platform is not None:
        for text in (platform.os_id, platform.os_name, getattr(platform, "family", None) and platform.family.value):
            system_words.update(w.lower() for w in str(text or "").replace("-", " ").split())
    try:  # the account's real name, whole and each part ("Ada Lovelace", "Ada", "Lovelace")
        import pwd
        real = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip()
    except (ImportError, KeyError, OSError):
        real = ""
    for value in [real] + real.split():
        if len(value) >= 3 and value.lower() not in system_words:
            out.setdefault(value, "[name]")
    try:  # DNS search domains (often a company's or a home router's name)
        resolv = Path("/etc/resolv.conf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        resolv = ""
    for line in resolv.splitlines():
        parts = line.split("#", 1)[0].split()
        if parts and parts[0] in ("search", "domain"):
            for value in parts[1:]:
                if value not in (".", "localdomain", "local", "lan", "home", "home.arpa"):
                    out.setdefault(value, "[network domain]")
    node = os.uname().nodename
    host, _dot, domain = node.partition(".")
    for value, label in ((node, "[computer name]"), (host, "[computer name]"), (domain, "[network domain]")):
        if value and value.lower() not in system_words and value.lower() not in ("localhost", "localdomain"):
            out.setdefault(value, label)
    return out


def run(steps: list[Step], report: Report, progress: Callable[[int, int, str], None] | None = None,
        should_stop: Callable[[], bool] | None = None, clock: Callable[[], float] = time.monotonic) -> Report:
    start = clock()
    for index, step in enumerate(steps):
        if should_stop and should_stop():
            report.stopped_early = True
            break
        if progress:
            progress(index, len(steps), step.name)
        t0 = clock()
        outcome, why, detail = step.run()
        report.checks.append(Check(step.section, step.name, outcome, why, clock() - t0, detail))
    report.total_seconds = clock() - start
    if progress:
        progress(len(steps), len(steps), "")
    return report


def new_report(context, service) -> Report:
    return Report(started=datetime.now().strftime("%Y-%m-%d %H:%M"), facts=facts(context, service))


def save(text: str, when: datetime | None = None, base: Path | None = None) -> Path:
    """Save a report under ~/.local/state/linux-command-center/self-tests/ and return its path."""
    from lcc.core.audit import default_audit_path
    folder = (base or default_audit_path().parent) / "self-tests"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / f"self-test-{(when or datetime.now()).strftime('%Y-%m-%d-%H%M%S')}.md"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


def run_all(registry, service, context, gamepad_probe=None, progress=None, should_stop=None) -> tuple[Report, str]:
    """The whole self-test: every step, then the report as hidden-personal-details Markdown."""
    from lcc.selftest.report import render
    report = new_report(context, service)
    run(build_plan(registry, service, context, gamepad_probe), report, progress, should_stop)
    return report, render(report, personal_values(getattr(context, "platform", None)))
