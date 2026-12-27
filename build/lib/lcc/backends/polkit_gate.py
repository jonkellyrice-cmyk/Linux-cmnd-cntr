"""Phase 5: ask Polkit for a fresh administrator authentication before a destructive operation.

The app asks Polkit to authorize its own process for one fixed action,
`io.github.jonkellyrice.LinuxCommandCenter.confirm-destructive`, whose policy file
(data/io.github.jonkellyrice.LinuxCommandCenter.policy) says `auth_admin`: an
administrator password every time, never remembered (not `auth_admin_keep`).

What this is and is not:
- It makes a person prove, freshly, that they are an administrator and mean it, even when
  the system service that does the work (e.g. UDisks2) would accept a permission Polkit
  still remembers from a few minutes ago.
- It is checked by the app itself, so it is a deliberate-intent gate, not the security
  boundary. The boundary stays the system service's own Polkit check.
- It fails closed: if the policy file is not installed, Polkit is unreachable, or the
  person cancels, the answer is "not authorized".

Two D-Bus methods are sent, both to org.freedesktop.PolicyKit1.Authority: CheckAuthorization,
with the AllowUserInteraction flag, and, only if that times out, CancelCheckAuthorization for
that same request so its prompt closes. Nothing else.
"""
from __future__ import annotations

import os
import uuid

try:
    from jeepney import DBusAddress, new_method_call
    from jeepney.io.blocking import open_dbus_connection
    HAVE_JEEPNEY = True
except ImportError:  # pragma: no cover
    HAVE_JEEPNEY = False

ACTION_ID = "io.github.jonkellyrice.LinuxCommandCenter.confirm-destructive"
POLKIT = "org.freedesktop.PolicyKit1"
AUTHORITY_PATH = "/org/freedesktop/PolicyKit1/Authority"
AUTHORITY = "org.freedesktop.PolicyKit1.Authority"
ALLOW_USER_INTERACTION = 1
CALL_TIMEOUT_S = 300.0


def process_start_time(stat_text: str) -> int:
    """Field 22 of /proc/<pid>/stat (start time in clock ticks). Pure. The command name
    (field 2) is in parentheses and may contain spaces, so split after the last ')'."""
    rest = stat_text[stat_text.rindex(")") + 2:].split()
    return int(rest[19])  # fields 3.. start at index 0, so field 22 is index 19


def subject_for(pid: int, start_time: int, uid: int) -> tuple:
    return ("unix-process", {"pid": ("u", pid), "start-time": ("t", start_time), "uid": ("i", uid)})


def build_call(pid: int, start_time: int, uid: int, cancel_id: str) -> tuple[str, tuple]:
    # No details: Polkit keeps "polkit.*" keys for privileged callers, so the prompt's text
    # comes from the policy file's <message>.
    return "(sa{sv})sa{ss}us", (subject_for(pid, start_time, uid), ACTION_ID, {}, ALLOW_USER_INTERACTION, cancel_id)


def _system_bus():
    return open_dbus_connection(bus="SYSTEM")


def _read_stat(pid: int) -> str:
    with open(f"/proc/{pid}/stat", encoding="ascii") as fh:
        return fh.read()


class FreshAuthGate:
    """authorize(title) -> (authorized, reason). Never raises; any doubt is "not authorized"."""

    def __init__(self, timeout: float = CALL_TIMEOUT_S, connect=None, read_stat=_read_stat) -> None:
        self.timeout = timeout
        self._connect = connect
        self._read_stat = read_stat

    def authorize(self, operation_title: str) -> tuple[bool, str]:
        if not HAVE_JEEPNEY and self._connect is None:
            return False, "the jeepney D-Bus library is not installed"
        try:
            pid = os.getpid()
            cancel_id = f"lcc-{uuid.uuid4().hex}"
            signature, body = build_call(pid, process_start_time(self._read_stat(pid)), os.getuid(), cancel_id)
            addr = DBusAddress(AUTHORITY_PATH, bus_name=POLKIT, interface=AUTHORITY)
            msg = new_method_call(addr, "CheckAuthorization", signature, body)
            with (self._connect or _system_bus)() as conn:
                try:
                    reply = conn.send_and_get_reply(msg, timeout=self.timeout)
                except TimeoutError:
                    # Close the prompt nobody is waiting for any more; its answer would be ignored.
                    try:
                        conn.send_and_get_reply(new_method_call(addr, "CancelCheckAuthorization", "s",
                                                                (cancel_id,)), timeout=5)
                    except Exception:  # noqa: BLE001
                        pass
                    raise
            if reply.header.message_type.name == "error":
                return False, f"Polkit refused: {reply.body[0] if reply.body else 'error'}"
            authorized, challenge, _details = reply.body[0]
        except Exception as exc:  # noqa: BLE001 - fail closed on anything
            return False, f"Polkit could not be asked: {type(exc).__name__}"
        if authorized is True:
            return True, "authorized"
        return False, "authentication was cancelled or failed" if challenge else "not authorized"
