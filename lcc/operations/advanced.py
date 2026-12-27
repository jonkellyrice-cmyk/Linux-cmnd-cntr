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
from lcc.backends.systemd_control import (SERVICE_NAME, ControlFailed, ControlNoAnswer, ControlUnavailable,
                                          PermissionNotGiven, build_request, check_unit)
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
# name a unit has, so an alias (e.g. display-manager.service) cannot get round it, and
# against the units a change would carry along (see knock_on_problem, install_problem).
# Not a "dbus-" prefix: ordinary services (bluetooth, NetworkManager) get "dbus-org.*"
# aliases once enabled, and the app must still be able to undo its own change.
PROTECTED_NAMES = frozenset({
    "dbus.service", "dbus-broker.service", "polkit.service", "display-manager.service", "sddm.service",
    "gdm.service", "lightdm.service", "auditd.service", "emergency.service", "rescue.service",
    "flatpak-system-helper.service", "accounts-daemon.service",
    # Phase 6: Fedora, Ubuntu and Debian equivalents (gdm3 is Debian's and Ubuntu's login manager).
    "gdm3.service", "apparmor.service", "unattended-upgrades.service",
    "packagekit.service", "packagekit-offline-update.service",
    # Opens a root shell with no password on the ninth console.
    "debug-shell.service",
})
PROTECTED_PREFIXES = ("systemd-", "polkit", "user@", "user-runtime-dir@", "getty@", "serial-getty@",
                      "autovt@", "container-getty@", "initrd-", "ostree-",
                      # updates and anything that may reboot to apply one
                      "rpm-ostree", "bootc", "uupd", "greenboot", "ublue-update",
                      # Phase 6: package updates on Fedora (dnf and dnf5), Ubuntu and Debian, Ubuntu's snaps,
                      # and firmware updates (fwupd)
                      "dnf-", "dnf5-", "apt-daily", "snapd.", "fwupd")
TRANSITIONAL = ("activating", "deactivating", "reloading", "refreshing")

# Allowed in Advanced Mode, but with a stronger warning in the preview (owner's decision after the
# Phase 4 review): these open remote access or can cut the network.
EXPOSURE_WARNINGS = {
    ("sshd.service", ("start", "restart", "enable")):
        "This lets other computers log in to this one over the network (remote login).",
    # Phase 6: Debian and Ubuntu name it ssh.service.
    ("ssh.service", ("start", "restart", "enable")):
        "This lets other computers log in to this one over the network (remote login).",
    ("ufw.service", ("stop", "disable")):  # restarting ufw re-applies the firewall
        "This turns off the firewall, so programs on this computer can be reached from the network.",
    ("networking.service", ("stop", "restart", "disable")):
        "Network and internet may stop working until it is started again or the computer restarts.",
    ("firewalld.service", ("stop", "restart", "disable")):
        "This turns off the firewall, so programs on this computer can be reached from the network.",
    ("NetworkManager.service", ("stop", "restart", "disable")):
        "Network and internet may stop working until it is started again or the computer restarts.",
}


def exposure_warning(action: str, names) -> str | None:
    for (name, actions), text in EXPOSURE_WARNINGS.items():
        if action in actions and name in names:
            return text
    return None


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


# Which properties carry a change over to other units (systemd.unit(5)). A stop travels to
# the units bound to, requiring, being part of, or having asked to be stopped with this one;
# a start pulls in the units this one requires, wants, binds to or upholds, and each started
# unit stops the units it conflicts with.
STOP_CARRIES = ("BoundBy", "RequiredBy", "ConsistsOf", "RequisiteOf", "PropagatesStopTo")
START_PULLS = ("Requires", "Wants", "BindsTo", "Upholds")
CONFLICTS = ("Conflicts", "ConflictedBy")
MAX_FOLLOWED = 200  # more units than this: refuse rather than guess


def _names(props: dict, keys) -> set[str]:
    return {str(n) for k in keys for n in props.get(k, ())}


def knock_on_problem(action: str, props: dict, lookup=None) -> str | None:
    """A protected unit that systemd would stop or start along with this change, if any.

    lookup(name) gives another unit's properties (read-only), or None if it cannot be read
    (then the change is refused: it could not be checked). Without lookup, only this unit's
    own lists are checked.

    A stop travels through every unit whatever its state, as systemd's stop jobs do; a restart
    only through running ones. Only a protected unit that is running (or unreadable) counts,
    since stopping one that is not running does nothing. For a start this is a heuristic, not
    systemd exactly: it follows inactive units only, because systemd's start requests through
    units already running (sysinit.target, basic.target) are dropped, and following them
    would refuse almost every start. A protected unit behind an already-running one can be
    missed."""
    unit = props.get("Id", "this service")
    if action in ("stop", "restart"):
        carries = (lambda p: True) if action == "stop" else (
            lambda p: p.get("ActiveState") in ("active", "activating", "reloading", "refreshing"))
        hit, too_many, unreadable = _follow(props, STOP_CARRIES, carries, lookup)
        if lookup is not None:
            hit = [n for n in hit if (lookup(n) or {}).get("ActiveState") not in ("inactive", "failed")]
        if too_many:
            return f"Stopping {unit} would affect too many other units to check, so this app will not do it."
        if unreadable:
            return f"Some units that depend on {unit} could not be read, so this app will not change it."
        if hit:
            return f"Doing this to {unit} would also stop {', '.join(hit)}, which the system needs."
    if action in ("start", "restart"):
        started, too_many, unreadable = _follow(props, START_PULLS,
                                                lambda p: p.get("ActiveState") in ("inactive", "failed"),
                                                lookup, collect_all=True)
        if too_many:
            return f"Starting {unit} would start too many other units to check, so this app will not do it."
        if unreadable:
            return f"Some units that {unit} starts could not be read, so this app will not start it."
        pulled = protected_among(started)
        if pulled:
            return f"Starting {unit} would also start {', '.join(pulled)}, which this app does not touch."
        conflicts = set(_names(props, CONFLICTS))
        for name in started:
            other = lookup(name) if lookup else None
            conflicts |= _names(other or {}, CONFLICTS)
        hit = protected_among(conflicts)
        if hit:
            return f"Starting {unit} would stop {', '.join(hit)}, which the system needs."
    return None


def _follow(props: dict, keys, carries, lookup, collect_all=False) -> tuple[list[str], bool, bool]:
    """Units reached from props through keys. Returns (protected ones, or all with collect_all;
    whether the walk was cut short; whether a unit could not be read). A unit is followed
    further only if carries(its props)."""
    unreadable = False
    seen: set[str] = set()
    todo = list(_names(props, keys))
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        if len(seen) > MAX_FOLLOWED:
            return [], True, unreadable
        if lookup is None or is_protected(name):
            continue
        other = lookup(name)
        if other is None:
            unreadable = True
            continue
        if carries(other):
            todo.extend(_names(other, keys) - seen)
    if collect_all:
        if lookup is not None:  # only units that would really be started (unreadable: assume so)
            seen = {n for n in seen if (lookup(n) or {}).get("ActiveState") != "active"}
        return sorted(seen), False, unreadable
    return protected_among(seen), False, unreadable


def parse_install(text: str) -> tuple[list[str], list[str], list[str]]:
    """Also=, Alias= and WantedBy=/RequiredBy=/UpheldBy= names from a unit file's [Install]
    section (pure). Enabling adds this unit to the last ones' dependencies."""
    also, alias, targets, section = [], [], [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line.startswith("["):
            section = line
            continue
        if section == "[Install]" and "=" in line:
            key, value = (x.strip() for x in line.split("=", 1))
            if key == "Also":
                also += value.split()
            elif key == "Alias":
                alias += value.split()
            elif key in ("WantedBy", "RequiredBy", "UpheldBy"):
                targets += value.split()
    return also, alias, targets


def install_problem(action: str, props: dict, install: tuple | None) -> str | None:
    """Enabling or disabling also acts on the unit file's Also= units and Alias= names, and
    ties the unit to the units named in WantedBy=/RequiredBy=/UpheldBy=."""
    if action not in ("enable", "disable"):
        return None
    unit = props.get("Id", "this service")
    if install is None:
        return f"The startup settings of {unit} could not be read, so this app will not change them."
    also, alias, *rest = install
    targets = rest[0] if rest else []
    hit = sorted(set(protected_among(also + alias)) | {n for n in also + alias if "%" in n})
    if hit:
        return f"Changing {unit} at startup would also change {', '.join(hit)}, which this app does not touch."
    tied = protected_among(targets)
    if tied:
        return (f"{unit} is set to start together with {', '.join(tied)}, which the system needs; "
                "this app does not change that.")
    return None


def check_action(action: str, props: dict, file_state: str,
                 install: tuple | None = None, lookup=None) -> str | None:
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
        if file_state == "enabled-runtime":
            return (f"{unit} was switched on only until the next restart, by another program. "
                    "This app does not change that; it ends when the computer restarts.")
        if file_state != "enabled":
            return f"{unit} does not start at startup. Nothing to do."
    return knock_on_problem(action, props, lookup) or install_problem(action, props, install)


WHAT_HAPPENS = {
    "start": "The service starts now. Whether it also starts at startup does not change.",
    "stop": "The service stops now. Programs that use it may stop working until it is started again. "
            "Whether it starts at startup does not change.",
    "restart": "The service stops and starts again now. Programs that use it may be interrupted briefly.",
    "enable": "The service will start at every startup from now on. It is not started now.",
    "disable": "The service will no longer start at startup. It keeps running until it is stopped or "
               "the computer restarts.",
}


def build_preview(action: str, props: dict, file_state: str,
                  install: tuple | None = None, lookup=None) -> Result:
    unit = props.get("Id", "?")
    problem = check_action(action, props, file_state, install, lookup)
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
    warning = exposure_warning(action, set(props.get("Names", ())) | {unit})
    if warning:
        pairs.insert(0, ("⚠ Warning", warning))
        return Result(Status.WARNING, f"Would {action} {unit}. {warning}", (KeyValue("Service change", tuple(pairs)),),
                      technical=f"D-Bus: {MANAGER}.LoadUnit + {UNIT_IFACE} properties + GetUnitFileState")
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


def unit_lookup(ctx):
    """lookup(name) for knock_on_problem: another unit's properties over read-only D-Bus."""
    def lookup(name: str) -> dict | None:
        try:
            path = ctx.system_bus.call(SYSTEMD, MANAGER_PATH, MANAGER, "LoadUnit", "s", (name,))[0]
            return ctx.system_bus.get_all(SYSTEMD, path, UNIT_IFACE)
        except DBusUnavailable:
            return None
    cache: dict[str, dict | None] = {}
    return lambda name: cache[name] if name in cache else cache.setdefault(name, lookup(name))


def read_install(ctx, props: dict) -> tuple | None:
    """The unit file's [Install] names (see parse_install), or None if it cannot be read. Read-only."""
    path = str(props.get("FragmentPath") or "")
    if not path.startswith("/") or not path.endswith(".service"):
        return None
    text = ctx.files.read(path)
    return None if text is None else parse_install(text)


def unit_choices(ctx) -> dict:
    loaded = ctx.system_bus.call(SYSTEMD, MANAGER_PATH, MANAGER, "ListUnits")[0]
    files = ctx.system_bus.call(SYSTEMD, MANAGER_PATH, MANAGER, "ListUnitFiles")[0]
    out: dict[str, str] = {}
    for u in loaded:
        out[str(u[0])] = f"{u[0]} — {u[1]}" if u[1] else str(u[0])
    for path, state in files:
        if state == "alias":  # offer each service once, by its own name
            continue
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
        install = read_install(ctx, props) if action in ("enable", "disable") else None
        return build_preview(action, props, file_state, install, unit_lookup(ctx))
    return preview


def _fingerprint(params, ctx) -> str:
    props, file_state = read_unit(ctx, params["unit"])
    return fingerprint_of(props, file_state) + "|" + repr(read_install(ctx, props))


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


def no_answer(ctx, unit: str, technical: str) -> Result:
    """systemd did not answer in time: the change may still happen. Say so, with what is there now."""
    summary = (f"No answer in time for {unit}. The change may still happen if permission is given later. "
               "Check the service before trying again.")
    try:
        props, file_state = read_unit(ctx, unit)
    except DBusUnavailable:
        return Result(Status.UNKNOWN, summary, technical=technical)
    return Result(Status.UNKNOWN, summary, (KeyValue("Service now", (
        ("Service", unit), ("Now", f"{props.get('ActiveState', '?')} ({props.get('SubState', '?')})"),
        ("Starts at startup", file_state))),), technical=technical)


def _make_run(action):
    def run(params, ctx) -> Result:
        unit = params["unit"]
        technical = f"D-Bus: {MANAGER} {action} ({unit}), interactive authorization allowed"
        try:
            # Guard inside the runner too: whatever called it, a protected unit is never changed.
            props, file_state = read_unit(ctx, unit)
            install = read_install(ctx, props) if action in ("enable", "disable") else None
            problem = check_action(action, props, file_state, install, unit_lookup(ctx))
            if problem:
                return Result(Status.FAILED, f"Nothing was changed. {problem}", technical=technical)
            ctx.systemd_control.change(action, unit)
            props = _settle(ctx, unit) if action in ("start", "stop", "restart") else props
            _props, file_state = read_unit(ctx, unit)
        except ValueError as exc:  # check_unit: not a single plain service unit
            return Result(Status.FAILED, "Nothing was changed: that is not a single service.",
                          technical=f"{technical}\n{exc}")
        except ControlNoAnswer as exc:
            return no_answer(ctx, unit, f"{technical}\n{exc}")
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
