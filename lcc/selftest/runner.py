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
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from lcc import __version__
from lcc.core.model import RiskLevel, Status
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


def _detail(result) -> str:
    """For problems: the result's own explanation lines, then the technical details."""
    lines = []
    for section in result.sections:
        for key, value in getattr(section, "pairs", ()) or ():
            lines.append(f"{key}: {value}")
    return "\n".join(x for x in ("\n".join(lines), result.technical, result.raw_output) if x)


def _first_choices(service, op, for_check: bool) -> tuple[dict | None, str]:
    """Parameters for an operation: the first value offered for each list, or why there are none."""
    if not op.params.params:
        return {}, ""
    options, message = service.options(op.id, for_check=for_check)
    params = {}
    for p in op.params.params:
        values = options.get(p.name) or []
        if not values:
            return None, message or f"No “{p.label}” to choose from on this computer."
        params[p.name] = values[0][0]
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
            params, why = _first_choices(service, op, for_check=False)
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
            params, why = _first_choices(service, op, for_check=True)
            if params is None:
                return NOT_HERE, why, ""
            result, target = service.check_preview(op.id, params)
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
        changing = [o for o in registry.all() if o.risk >= RiskLevel.MODERATE]
        for op in changing:
            try:
                service.run(op.id, {})
            except OperationRefused:
                continue
            return FAILED, f"“{op.title}” was not refused without a preview and confirmation.", ""
        return WORKS, (f"All {len(changing)} changing operations were refused when asked to run without a "
                       "preview and confirmation."), ""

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


def personal_values() -> dict[str, str]:
    """Values the report hides: home folder, user name, computer name."""
    out = {}
    home = os.path.expanduser("~")
    if home not in ("/", "~"):
        out[home] = "~"
    try:
        out[getpass.getuser()] = "[user]"
    except Exception:  # noqa: BLE001
        pass
    out[os.uname().nodename] = "[computer name]"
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
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"self-test-{(when or datetime.now()).strftime('%Y-%m-%d-%H%M%S')}.md"
    path.write_text(text, encoding="utf-8")
    return path


def run_all(registry, service, context, gamepad_probe=None, progress=None, should_stop=None) -> tuple[Report, str]:
    """The whole self-test: every step, then the report as hidden-personal-details Markdown."""
    from lcc.selftest.report import render
    report = new_report(context, service)
    run(build_plan(registry, service, context, gamepad_probe), report, progress, should_stop)
    return report, render(report, personal_values())
