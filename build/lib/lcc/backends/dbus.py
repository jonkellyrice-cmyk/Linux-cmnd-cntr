"""Minimal read-only D-Bus client (pure Python, via jeepney).

Phase 1 only reads properties and calls listing methods. Each call names a
fixed bus name, object path, interface and method from trusted code.

Phase 4: the methods this client may call are listed in READ_METHODS and nothing else
is sent. Its calls never carry the interactive-authorization flag. Changes to systemd
go only through lcc.backends.systemd_control.
"""
from __future__ import annotations

from typing import Any

try:
    from jeepney import DBusAddress, new_method_call
    from jeepney.io.blocking import open_dbus_connection
    HAVE_JEEPNEY = True
except ImportError:  # pragma: no cover - reported as UNSUPPORTED at run time
    HAVE_JEEPNEY = False


class DBusUnavailable(Exception):
    pass


class DBusRefused(Exception):
    """A method that is not on the read-only list. A bug in trusted code, never user input."""


# (interface, method) pairs that only read. Anything else is refused before it is sent.
READ_METHODS = frozenset({
    ("org.freedesktop.DBus.Properties", "Get"),
    ("org.freedesktop.DBus.Properties", "GetAll"),
    ("org.freedesktop.DBus.ObjectManager", "GetManagedObjects"),
    ("org.freedesktop.systemd1.Manager", "ListUnits"),
    ("org.freedesktop.systemd1.Manager", "ListUnitsFiltered"),
    ("org.freedesktop.systemd1.Manager", "ListUnitFiles"),
    ("org.freedesktop.systemd1.Manager", "GetUnitFileState"),
    # Loads a unit's description into systemd's memory so its properties can be read. Needs no
    # permission and changes no unit, setting or running service.
    ("org.freedesktop.systemd1.Manager", "LoadUnit"),
})


def _v(variant: Any) -> Any:
    """jeepney returns a D-Bus variant as a (signature, value) pair."""
    return variant[1]


class DBusClient:
    def __init__(self, bus: str = "SYSTEM", timeout: float = 5.0) -> None:
        self.bus = bus
        self.timeout = timeout

    def call(self, name: str, path: str, interface: str, method: str,
             signature: str | None = None, body: tuple = ()) -> tuple:
        if (interface, method) not in READ_METHODS:
            raise DBusRefused(f"{interface}.{method} is not a read-only method")
        if not HAVE_JEEPNEY:
            raise DBusUnavailable("the jeepney D-Bus library is not installed")
        addr = DBusAddress(path, bus_name=name, interface=interface)
        msg = new_method_call(addr, method, signature, body) if signature else new_method_call(addr, method)
        try:
            with open_dbus_connection(bus=self.bus) as conn:
                reply = conn.send_and_get_reply(msg, timeout=self.timeout)
        except (OSError, KeyError, TimeoutError) as exc:
            raise DBusUnavailable(f"cannot reach the {self.bus.lower()} bus: {exc}") from exc
        if reply.header.message_type.name == "error":
            raise DBusUnavailable(f"{name}: {reply.body[0] if reply.body else 'error'}")
        return reply.body

    def get_property(self, name: str, path: str, interface: str, prop: str) -> Any:
        body = self.call(name, path, "org.freedesktop.DBus.Properties", "Get", "ss", (interface, prop))
        return _v(body[0])

    def get_all(self, name: str, path: str, interface: str) -> dict[str, Any]:
        body = self.call(name, path, "org.freedesktop.DBus.Properties", "GetAll", "s", (interface,))
        return {k: _v(v) for k, v in body[0].items()}

    def managed_objects(self, name: str, path: str) -> dict[str, dict[str, dict[str, Any]]]:
        body = self.call(name, path, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        return {path: {iface: {k: _v(v) for k, v in props.items()}
                       for iface, props in ifaces.items()}
                for path, ifaces in body[0].items()}
