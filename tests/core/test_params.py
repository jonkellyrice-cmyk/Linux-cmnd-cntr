import unittest

from lcc.core.params import (FLATPAK_APP_ID, SYSTEMD_UNIT, Choice, Identifier, IntRange, ParamError,
                             ParamSchema)


class Params(unittest.TestCase):
    def setUp(self):
        self.schema = ParamSchema((
            Identifier("app", "App", FLATPAK_APP_ID),
            Identifier("unit", "Service", SYSTEMD_UNIT),
            IntRange("lines", "Lines", 1, 1000),
            Choice("scope", "Scope", ("system", "user")),
        ))
        self.good = {"app": "org.mozilla.firefox", "unit": "sshd.service", "lines": 50, "scope": "user"}

    def test_valid(self):
        self.assertEqual(self.schema.validate(self.good), self.good)

    def test_unknown_keys_rejected(self):
        with self.assertRaises(ParamError):
            self.schema.validate({**self.good, "extra": "--force"})

    def test_missing_rejected(self):
        bad = dict(self.good)
        del bad["unit"]
        with self.assertRaises(ParamError):
            self.schema.validate(bad)

    def test_injection_and_traversal_rejected(self):
        attempts = [
            "--system", "-rf", "org.x.y; rm -rf /", "org.x.y && reboot", "$(reboot)", "`id`",
            "org.x.y\nrm", "../../etc/passwd", "org/x/y", "org.x.y ", " org.x.y", "org.x.y\x00",
            "org.x.y|cat", "a" * 300, "", "org..x.y",
        ]
        for value in attempts:
            with self.subTest(value=value), self.assertRaises(ParamError):
                self.schema.validate({**self.good, "app": value})

    def test_unit_shape(self):
        for value in ("sshd", "sshd.service;reboot", "-x.service", "../a.service"):
            with self.subTest(value=value), self.assertRaises(ParamError):
                self.schema.validate({**self.good, "unit": value})

    def test_int_range_rejects_bool_and_strings(self):
        for value in (True, "5", 0, 1001, 2.5, None):
            with self.subTest(value=value), self.assertRaises(ParamError):
                self.schema.validate({**self.good, "lines": value})

    def test_choice(self):
        with self.assertRaises(ParamError):
            self.schema.validate({**self.good, "scope": "root"})


if __name__ == "__main__":
    unittest.main()
