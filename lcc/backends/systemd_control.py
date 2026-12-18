"""Phase 4: the only code in the app that asks systemd to change something.

It can call exactly five methods of org.freedesktop.systemd1.Manager on the system
bus: StartUnit, StopUnit, RestartUnit, EnableUnitFiles and DisableUnitFiles. The
method, its signature and every argument except the unit name are fixed here.
The unit name is checked again here (a single ".service" unit, no template, no
option-like or path-like text), whatever the caller already checked.

Each call carries the D-Bus flag ALLOW_INTERACTIVE_AUTHORIZATION. systemd then asks
Polkit, and Polkit may show the desktop's own permission prompt. The app never sees
a password and never runs as root. A refusal comes back as PermissionNotGiven.

Not offered, on purpose: daemon reload, masking, isolate, power actions, killing,
setting properties, user services. systemctl is not used: it can do all of those.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

try:
    from jeepney import DBusAddress, new_method_call
    from jeepney.low_level import HeaderFields, MessageFlag
    from jeepney.io.blocking import open_dbus_connection
    HAVE_JEEPNEY = True
except ImportError:  # pragma: no cover - reported as UNSUPPORTED at run time
    HAVE_JEEPNEY = False

SYSTEMD = "org.freedesktop.systemd1"
MANAGER_PATH = "/org/freedesktop/systemd1"
MANAGER = "org.freedesktop.systemd1.Manager"
# A plain service unit: no template without an instance ("x@.service"), nothing option- or path-like.
SERVICE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9:_.@-]*\.service")
# Long: the call waits while the person answers the permission prompt.
CALL_TIMEOUT_S = 300.0


class ControlUnavailable(Exception):
    """The system bus or the jeepney library is not available."""


class PermissionNotGiven(Exception):
    """Polkit (or the person) said no. Nothing was changed."""


class ControlFailed(Exception):
    """systemd refused or failed the request. The message is systemd's."""


class ControlNoAnswer(Exception):
    """No answer in time. The request may still be carried out (for example if the
    permission prompt is answered later), so the outcome is unknown, not a failure."""


@dataclass(frozen=True)
class Request:
    action: str
    method: str
    signature: str
    body: tuple


def check_unit(unit: object) -> str:
    if not isinstance(unit, str) or len(unit) > 255 or not SERVICE_NAME.fullmatch(unit) \
            or "@." in unit or ".." in unit:
        raise ValueError("not a single service unit name")
    return unit


def build_request(action: str, unit: str) -> Request:
    """Pure: the exact D-Bus call for one action on one unit."""
    unit = check_unit(unit)
    if action == "start":
        return Request(action, "StartUnit", "ss", (unit, "replace"))
    if action == "stop":
        return Request(action, "StopUnit", "ss", (unit, "replace"))
    if action == "restart":
        return Request(action, "RestartUnit", "ss", (unit, "replace"))
    if action == "enable":  # runtime=False (permanent), force=False (never overwrite links)
        return Request(action, "EnableUnitFiles", "asbb", ([unit], False, False))
    if action == "disable":  # runtime=False
        return Request(action, "DisableUnitFiles", "asb", ([unit], False))
    raise ValueError(f"unknown action {action!r}")


DENIED_ERRORS = ("org.freedesktop.DBus.Error.AccessDenied",
                 "org.freedesktop.DBus.Error.InteractiveAuthorizationRequired",
                 "org.freedesktop.PolicyKit1.Error.NotAuthorized")


class SystemdControl:
    def __init__(self, bus: str = "SYSTEM", timeout: float = CALL_TIMEOUT_S) -> None:
        self.bus = bus
        self.timeout = timeout

    def change(self, action: str, unit: str) -> tuple:
        req = build_request(action, unit)
        if not HAVE_JEEPNEY:
            raise ControlUnavailable("the jeepney D-Bus library is not installed")
        addr = DBusAddress(MANAGER_PATH, bus_name=SYSTEMD, interface=MANAGER)
        msg = new_method_call(addr, req.method, req.signature, req.body)
        msg.header.flags |= MessageFlag.allow_interactive_authorization
        try:
            with open_dbus_connection(bus=self.bus) as conn:
                reply = conn.send_and_get_reply(msg, timeout=self.timeout)
        except TimeoutError as exc:  # before OSError: TimeoutError is a subclass of it
            raise ControlNoAnswer("systemd did not answer in time (was the permission prompt left open?)") from exc
        except (OSError, KeyError) as exc:
            raise ControlUnavailable(f"cannot reach the system bus: {exc}") from exc
        if reply.header.message_type.name == "error":
            name = reply.header.fields.get(HeaderFields.error_name, "")
            text = str(reply.body[0]) if reply.body else name
            if name in DENIED_ERRORS:
                raise PermissionNotGiven(text)
            raise ControlFailed(text)
        return reply.body
