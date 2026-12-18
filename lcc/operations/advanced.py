"""Advanced Mode (Phase 4): manage one system service at a time. High risk.

Scope, enforced here and tested:
- one target per run: a single, validated `.service` unit, never a pattern or a list;
- protected units are refused, under any of their names (aliases included), at preview
  and again inside the runner just before the change: the units the desktop, the
  permission system, logins, updates and systemd itself depend on;
- a change is made only through lcc.backends.systemd_control (five fixed systemd
  methods, each authorised by Polkit). Reading uses the read-only D-Bus client.

Not offered: masking, daemon reload, user services, power actions, and anything that
targets more than one unit.
"""
from __future__ import annotations

import time

from lcc.backends.dbus import DBusUnavailable
from lcc.backends.systemd_control import (SERVICE_NAME, ControlFailed, ControlUnavailable, PermissionNotGiven,
                                          build_request, check_unit)
from lcc.core.model import Effect, KeyValue, Result, RiskLevel, Status
from lcc.core.params import Identifier, ParamError, ParamSchema
from lcc.core.registry import Category, Operation, Registry, Reversibility

SYSTEMD = "org.freedesktop.systemd1"
MANAGER_PATH = "/org/freedesktop/systemd1"
MANAGER = "org.freedesktop.systemd1.Manager"
UNIT_IFACE = "org.freedesktop.systemd1.Unit"

UNIT_PARAMS = ParamSchema((Identifier("unit", "Service", SERVICE_NAME.pattern),))
MAX_LISTED = 1000
SETTLE_S = 30.0  # how long to wait for a start or stop to finish before reporting

# Units this app never changes. Exact names, then name prefixes. Checked against every
# name a unit has, so an alias (e.g. display-manager.service) cannot get round it.
PROTECTED_NAMES = frozenset({
    "dbus.service", "dbus-broker.service", "polkit.service", "display-manager.service", "sddm.service",
    "gdm.service", "lightdm.service", "rpm-ostreed.service", "auditd.service", "emergency.service",
    "rescue.service", "flatpak-system-helper.service", "accounts-daemon.service",
})
PROTECTED_PREFIXES = ("systemd-", "dbus-", "polkit", "user@", "user-runtime-dir@", "getty@", "serial-getty@",
                      "autovt@", "container-getty@", "initrd-", "ostree-")
TRANSITIONAL = ("activating", "deactivating", "reloading", "refreshing")


# ---------------------------------------------------------------- pure checks

def is_protected(name: str) -> bool:
    return name in PROTECTED_NAMES or name.startswith(PROTECTED_PREFIXES)


def protected_among(names) -> list[str]:
    return sorted(n for n in names if is_protected(str(n)))


def fingerprint_of(props: dict, file_state: str) -> str:
    names = ",".join(sorted(str(n) for n in props.get("Names", ())))
    return "|".join((str(props.get("Id", "")), names, str(props.get("LoadState", "")),
                     str(props.get("ActiveState", "")), str(props.get("SubState", "")), file_state,
                     str(props.get("FragmentPath", ""))))


def check_action(action: str, props: dict, file_state: str) -> str | None:
    """Why this action cannot or need not be done now, or None if it can."""
    unit = props.get("Id", "this service")
    names = list(props.get("Names", ())) or [unit]
    if protected_among(names):
        return f"{unit} is essential to the system, so this app will not change it."
    load = props.get("LoadState")
    if load == "masked" or file_state.startswith("masked"):
        return f"{unit} is blocked (masked). This app does not unblock services."
    if load != "loaded":
        return f"{unit} is not installed on this computer."
    active = props.get("ActiveState")
    if action == "start":
        if props.get("RefuseManualStart"):
            return f"{unit} cannot be started by hand; other parts of the system start it."
        if active in ("active", "activating", "reloading"):
            return f"{unit} is already running. Nothing to do."
    elif action == "stop":
        if props.get("RefuseManualStop"):
            return f"{unit} cannot be stopped by hand."
        if active in ("inactive", "failed", "deactivating"):
            return f"{unit} is not running. Nothing to do."
    elif action == "restart":
        if props.get("RefuseManualStart") or props.get("RefuseManualStop"):
            return f"{unit} cannot be restarted by hand."
    elif action == "enable":
        if file_state in ("enabled", "enabled-runtime"):
            return f"{unit} already starts at startup. Nothing to do."
        if file_state != "disabled":
            return (f"{unit} cannot be switched on at startup (its setting is “{file_state}”: "
                    "other parts of the system decide when it runs).")
    elif action == "disable":
        if file_state not in ("enabled", "enabled-runtime"):
            return f"{unit} does not start at startup. Nothing to do."
    return None


WHAT_HAPPENS = {
    "start": "The service starts now. Whether it also starts at startup does not change.",
    "stop": "The service stops now. Programs that use it may stop working until it is started again. "
            "Whether it starts at startup does not change.",
    "restart": "The service stops and starts again now. Programs that use it may be interrupted briefly.",
    "enable": "The service will start at every startup from now on. It is not started now.",
    "disable": "The service will no longer start at startup. It keeps running until it is stopped or "
               "the computer restarts.",
}


def build_preview(action: str, props: dict, file_state: str) -> Result:
    unit = props.get("Id", "?")
    problem = check_action(action, props, file_state)
    if problem:
        return Result(Status.FAILED, problem)
    needed_by = sorted(set(props.get("RequiredBy", ())) | set(props.get("WantedBy", ())))
    pairs = [("Service", unit),
             ("Description", props.get("Description") or "—"),
             ("Now", f"{props.get('ActiveState', '?')} ({props.get('SubState', '?')})"),
             ("Starts at startup", file_state or "unknown"),
             ("What happens", WHAT_HAPPENS[action])]
    if action in ("stop", "restart", "disable") and needed_by:
        pairs.append(("Other parts that use it", ", ".join(needed_by[:12]) + (" …" if len(needed_by) > 12 else "")))
    if action == "restart" and props.get("ActiveState") != "active":
        pairs.append(("Note", "It is not running now, so restarting starts it."))
    return Result(Status.WARNING, f"Would {action} {unit}.", (KeyValue("Service change", tuple(pairs)),),
                  technical=f"D-Bus: {MANAGER}.LoadUnit + {UNIT_IFACE} properties + GetUnitFileState")


# ---------------------------------------------------------------- reading (read-only D-Bus)

def read_unit(ctx, unit: str) -> tuple[dict, str]:
    unit = check_unit(unit)
    path = ctx.system_bus.call(SYSTEMD, MANAGER_PATH, MANAGER, "LoadUnit", "s", (unit,))[0]
    props = ctx.system_bus.get_all(SYSTEMD, path, UNIT_IFACE)
    try:
        file_state = str(ctx.system_bus.call(SYSTEMD, MANAGER_PATH, MANAGER, "GetUnitFileState", "s", (unit,))[0])
    except DBusUnavailable:
        file_state = str(props.get("UnitFileState", "") or "unknown")
    return props, file_state


def unit_choices(ctx) -> dict:
    loaded = ctx.system_bus.call(SYSTEMD, MANAGER_PATH, MANAGER, "ListUnits")[0]
    files = ctx.system_bus.call(SYSTEMD, MANAGER_PATH, MANAGER, "ListUnitFiles")[0]
    out: dict[str, str] = {}
    for u in loaded:
        out[str(u[0])] = f"{u[0]} — {u[1]}" if u[1] else str(u[0])
    for path, _state in files:
        out.setdefault(str(path).rsplit("/", 1)[-1], str(path).rsplit("/", 1)[-1])
    items = []
    for name, label in out.items():
        if is_protected(name):
            continue
        try:
            UNIT_PARAMS.validate({"unit": name})
            check_unit(name)
        except (ParamError, ValueError):
            continue
        items.append((name, label))
    return {"unit": sorted(items)[:MAX_LISTED]}


# ---------------------------------------------------------------- composition

def _make_preview(action):
    def preview(params, ctx) -> Result:
        try:
            props, file_state = read_unit(ctx, params["unit"])
        except DBusUnavailable as exc:
            return Result(Status.UNSUPPORTED, "The service manager (systemd) could not be reached.", technical=str(exc))
        return build_preview(action, props, file_state)
    return preview


def _fingerprint(params, ctx) -> str:
    props, file_state = read_unit(ctx, params["unit"])
    return fingerprint_of(props, file_state)


def _settle(ctx, unit: str, sleep=time.sleep, clock=time.monotonic) -> dict:
    deadline = clock() + SETTLE_S
    props, _ = read_unit(ctx, unit)
    while props.get("ActiveState") in TRANSITIONAL and clock() < deadline:
        sleep(0.5)
        props, _ = read_unit(ctx, unit)
    return props


def outcome(action: str, unit: str, props: dict, file_state: str) -> Result:
    active = props.get("ActiveState")
    state = KeyValue("Service now", (("Service", unit), ("Now", f"{active} ({props.get('SubState', '?')})"),
                                     ("Starts at startup", file_state)))
    if action in ("start", "restart"):
        if active == "active":
            return Result(Status.OK, f"{unit} is running.", (state,))
        if active in TRANSITIONAL:
            return Result(Status.UNKNOWN, f"{unit} is still starting. Check again in a moment.", (state,))
        return Result(Status.FAILED, f"{unit} did not start. “Show Logs for a Service” may say why.", (state,))
    if action == "stop":
        if active in ("inactive", "failed"):
            return Result(Status.OK, f"{unit} is stopped.", (state,))
        return Result(Status.UNKNOWN, f"{unit} is still {active}.", (state,))
    if action == "enable":
        ok = file_state in ("enabled", "enabled-runtime")
        return Result(Status.OK if ok else Status.UNKNOWN,
                      f"{unit} will start at startup." if ok else f"{unit}: startup setting is now “{file_state}”.",
                      (state,))
    ok = file_state not in ("enabled", "enabled-runtime")
    return Result(Status.OK if ok else Status.UNKNOWN,
                  f"{unit} will no longer start at startup." if ok else f"{unit} still starts at startup.", (state,))


def _make_run(action):
    def run(params, ctx) -> Result:
        unit = params["unit"]
        technical = f"D-Bus: {MANAGER} {action} ({unit}), interactive authorization allowed"
        try:
            # Guard inside the runner too: whatever called it, a protected unit is never changed.
            props, file_state = read_unit(ctx, unit)
            problem = check_action(action, props, file_state)
            if problem:
                return Result(Status.FAILED, f"Nothing was changed. {problem}", technical=technical)
            ctx.systemd_control.change(action, unit)
            props = _settle(ctx, unit) if action in ("start", "stop", "restart") else props
            _props, file_state = read_unit(ctx, unit)
        except ValueError as exc:  # check_unit: not a single plain service unit
            return Result(Status.FAILED, "Nothing was changed: that is not a single service.",
                          technical=f"{technical}\n{exc}")
        except PermissionNotGiven as exc:
            return Result(Status.FAILED, "Permission was not given, so nothing was changed.",
                          technical=f"{technical}\n{exc}")
        except (ControlUnavailable, DBusUnavailable) as exc:
            return Result(Status.UNSUPPORTED, "The service manager (systemd) could not be reached.",
                          technical=f"{technical}\n{exc}")
        except ControlFailed as exc:
            return Result(Status.FAILED, f"systemd could not {action} {unit}.", technical=f"{technical}\n{exc}")
        r = outcome(action, unit, props if action in ("start", "stop", "restart") else _props, file_state)
        return Result(r.status, r.summary, r.sections, technical=technical)
    return run


SPECS = (
    ("start", "Start a Service", "Starts a system service that is not running.",
     Reversibility.UNDO, "Stop it again with “Stop a Service”."),
    ("stop", "Stop a Service", "Stops a running system service until it is started again or the computer restarts.",
     Reversibility.UNDO, "Start it again with “Start a Service” (or restart the computer, if it starts at startup)."),
    ("restart", "Restart a Service", "Stops and starts a system service, for example after it stopped working.",
     Reversibility.NONE, "A restart cannot be undone, but the service keeps its settings."),
    ("enable", "Start a Service at Startup", "Makes a system service start every time the computer starts.",
     Reversibility.UNDO, "Undo with “Don't Start a Service at Startup”."),
    ("disable", "Don't Start a Service at Startup", "Stops a system service from starting when the computer starts. "
     "It keeps running until it is stopped.",
     Reversibility.UNDO, "Undo with “Start a Service at Startup”."),
)


def register(reg: Registry) -> None:
    for action, title, summary, reversible, undo in SPECS:
        reg.register(Operation(
            id=f"advanced.service_{action}", title=title, category=Category.ADVANCED, summary=summary,
            risk=RiskLevel.HIGH, effects=(Effect.CHANGES_SERVICES,), run=_make_run(action),
            preview=_make_preview(action), fingerprint=_fingerprint, params=UNIT_PARAMS, choices=unit_choices,
            timeout_s=360, reversible=reversible, undo_hint=undo,
            technical=f"systemd over D-Bus: Manager.{build_request(action, 'x.service').method}, authorised by Polkit",
            keywords=("service", "systemd", "daemon", action, "advanced")))
