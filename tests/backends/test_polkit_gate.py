import os
import unittest
from types import SimpleNamespace

from lcc.backends import polkit_gate
from lcc.backends.polkit_gate import ACTION_ID, FreshAuthGate, build_call, process_start_time

STAT = "1234 (my (odd) app) S 1 1234 1234 0 -1 4194560 100 0 0 0 5 6 0 0 20 0 3 0 987654 1000 200"


class Reply:
    def __init__(self, body, kind="method_return"):
        self.body = body
        self.header = SimpleNamespace(message_type=SimpleNamespace(name=kind))


class Conn:
    def __init__(self, reply=None, exc=None):
        self.reply, self.exc, self.sent = reply, exc, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def send_and_get_reply(self, msg, timeout):
        self.sent.append((msg, timeout))
        if self.exc:
            raise self.exc
        return self.reply


def gate(conn):
    return FreshAuthGate(timeout=7, connect=lambda: conn, read_stat=lambda pid: STAT)


class StartTime(unittest.TestCase):
    def test_field_22_after_a_name_with_spaces_and_parentheses(self):
        self.assertEqual(process_start_time(STAT), 987654)

    def test_bad_stat_raises(self):
        with self.assertRaises((ValueError, IndexError)):
            process_start_time("garbage")


class Call(unittest.TestCase):
    def test_one_fixed_action_with_interaction_and_this_process(self):
        sig, body = build_call(42, 99, 1000, "lcc-abc")
        self.assertEqual(sig, "(sa{sv})sa{ss}us")
        subject, action, details, flags, cancel_id = body
        self.assertEqual(subject, ("unix-process", {"pid": ("u", 42), "start-time": ("t", 99), "uid": ("i", 1000)}))
        self.assertEqual(action, ACTION_ID)
        self.assertEqual(flags, 1)
        self.assertEqual(cancel_id, "lcc-abc")
        self.assertEqual(details, {})  # polkit.* keys are for privileged callers

    @unittest.skipUnless(polkit_gate.HAVE_JEEPNEY, "jeepney not installed")
    def test_sends_only_check_authorization_to_polkit(self):
        conn = Conn(Reply([(True, False, {})]))
        self.assertEqual(gate(conn).authorize("Erase disk"), (True, "authorized"))
        (msg, timeout), = conn.sent
        from jeepney.low_level import HeaderFields
        f = msg.header.fields
        self.assertEqual(f[HeaderFields.member], "CheckAuthorization")
        self.assertEqual(f[HeaderFields.destination], "org.freedesktop.PolicyKit1")
        self.assertEqual(f[HeaderFields.interface], "org.freedesktop.PolicyKit1.Authority")
        self.assertEqual(msg.body[0][1]["pid"], ("u", os.getpid()))
        self.assertEqual(msg.body[1], ACTION_ID)
        self.assertTrue(msg.body[4].startswith("lcc-"))
        self.assertEqual(timeout, 7)

    @unittest.skipUnless(polkit_gate.HAVE_JEEPNEY, "jeepney not installed")
    def test_timeout_cancels_that_same_prompt_and_says_no(self):
        conn = Conn(exc=TimeoutError())
        ok, _ = gate(conn).authorize("x")
        self.assertFalse(ok)
        from jeepney.low_level import HeaderFields
        (check, _), (cancel, _) = conn.sent
        self.assertEqual(cancel.header.fields[HeaderFields.member], "CancelCheckAuthorization")
        self.assertEqual(cancel.body, (check.body[4],))


@unittest.skipUnless(polkit_gate.HAVE_JEEPNEY, "jeepney not installed")
class FailsClosed(unittest.TestCase):
    def check_denied(self, conn):
        ok, why = gate(conn).authorize("Erase disk")
        self.assertFalse(ok)
        self.assertTrue(why)

    def test_not_authorized(self):
        self.check_denied(Conn(Reply([(False, False, {})])))

    def test_cancelled(self):
        ok, why = gate(Conn(Reply([(False, True, {})]))).authorize("x")
        self.assertFalse(ok)
        self.assertIn("cancelled", why)

    def test_error_reply_eg_action_not_installed(self):
        self.check_denied(Conn(Reply(["Action is not registered"], kind="error")))

    def test_no_bus(self):
        self.check_denied(Conn(exc=OSError("no bus")))

    def test_timeout(self):
        self.check_denied(Conn(exc=TimeoutError()))

    def test_malformed_reply(self):
        self.check_denied(Conn(Reply([])))
        self.check_denied(Conn(Reply(["nonsense"])))

    def test_truthy_but_not_true_is_not_authorized(self):
        self.check_denied(Conn(Reply([(1, False, {})])))

    def test_unreadable_stat(self):
        def boom(pid):
            raise PermissionError
        ok, _ = FreshAuthGate(connect=lambda: Conn(Reply([(True, False, {})])), read_stat=boom).authorize("x")
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
