"""Findings of the 2026-12-27 audit: results that claimed more than the program told us."""
import json
import unittest

from lcc.core.model import KeyValue, Status
from lcc.operations import hardware, network, packages, software, storage, system


class Journal(unittest.TestCase):
    STDERR = ("Hint: You are currently not seeing messages from other users and the system.\n"
              "      Users in groups 'adm', 'systemd-journal', 'wheel' can see all messages.\n")

    def test_no_system_access_is_not_reported_as_clean(self):
        r = system.limited(system.parse_journal(""), self.STDERR)
        self.assertIs(r.status, Status.UNKNOWN)
        self.assertIn("not allowed to read the system's log", r.summary)
        self.assertIs(system.limited(system.parse_journal(""), "").status, Status.OK)
        self.assertNotIn("--quiet", system.JOURNAL_ARGS + system.SERVICE_LOG_ARGS)

    def test_no_entries_line_means_nothing_logged(self):  # review of #10: printed without --quiet
        self.assertIs(system.parse_journal("-- No entries --\n").status, Status.OK)
        r = system.parse_service_journal("x.service", "-- No entries --\n")
        self.assertIn("logged nothing", r.summary)

    def test_long_repeated_and_byte_messages(self):
        self.assertEqual(system._msg(None), "(message too long to show)")
        self.assertEqual(system._msg(["one", "two"]), "one / two")
        self.assertEqual(system._msg([104, 105]), "hi")
        line = json.dumps({"PRIORITY": "3", "__REALTIME_TIMESTAMP": "1766800000000000", "MESSAGE": None})
        row = system.parse_journal(line).sections[0].rows[0]
        self.assertEqual(row[3], "(message too long to show)")
        self.assertRegex(row[0], r"^\w{3} \d{2} \w{3} \d{2}:\d{2}:\d{2}$")  # the day as well as the time

    def test_unverified_image_names(self):
        ref = {"container-image-reference": "ostree-unverified-registry:ghcr.io/ublue-os/bazzite:stable"}
        self.assertEqual(system._image(ref), "ghcr.io/ublue-os/bazzite:stable")
        ref = {"container-image-reference": "ostree-image-signed:docker://ghcr.io/ublue-os/bazzite-nvidia:stable"}
        self.assertEqual(system._image(ref), "ghcr.io/ublue-os/bazzite-nvidia:stable")


class Updates(unittest.TestCase):
    def test_runtimes_count_and_unknown_system_update_is_not_up_to_date(self):
        self.assertNotIn("--app", software.FLATPAK_UPDATES_ARGS)
        # rpm-ostree knows of no newer version (its own check is off on Bazzite), apps up to date.
        os_info = system.parse_rpm_ostree(json.dumps({"deployments": [
            {"booted": True, "checksum": "a", "version": "42.1", "container-image-reference": "x"}]}))
        r = software.build_updates(os_info, [], None, None)
        self.assertIs(r.status, Status.UNKNOWN)
        self.assertNotIn("up to date", r.summary.lower())

    def test_pkcon_without_results_is_not_up_to_date(self):
        with self.assertRaises(ValueError):
            packages.parse_updates("Transaction:\tGetting updates\nStatus:\tFinished\n")


class Connectivity(unittest.TestCase):
    def test_checks_off_means_not_checked(self):
        for enabled, available in ((False, True), (True, False)):
            with self.subTest(enabled=enabled, available=available):
                r = network.build_connectivity(4, enabled, available)
                self.assertIs(r.status, Status.UNKNOWN)
                self.assertIn("was not checked", r.summary)
        self.assertIs(network.build_connectivity(4, True, True).status, Status.OK)

    def test_shared_addresses_are_not_called_public(self):
        self.assertIn("VPN", network._scope("100.101.102.103"))
        self.assertEqual(network._scope("8.8.8.8"), "Internet (public)")


class FreeSpace(unittest.TestCase):
    def test_reserved_space_counts_as_full(self):
        gb = 10 ** 9
        # ext4: 100 GB, 95 used, 0 free for you (5 GB reserved for the system).
        r = storage.build_free_space([("/home", "/dev/sda1", "ext4", 100 * gb, 95 * gb, 0)])
        self.assertIs(r.status, Status.FAILED)

    def test_familiar_names_first(self):
        self.assertLess(storage._familiar("/"), storage._familiar("/sysroot"))
        self.assertLess(storage._familiar("/var"), storage._familiar("/sysroot/ostree/deploy"))


class Processor(unittest.TestCase):
    def test_arm_board_block_is_not_a_processor(self):
        text = ("processor\t: 0\nBogoMIPS\t: 108.00\n\nprocessor\t: 1\nBogoMIPS\t: 108.00\n\n"
                "Hardware\t: BCM2835\nRevision\t: c03111\nModel\t\t: Raspberry Pi 4 Model B\n")
        r = hardware.parse_cpuinfo(text)
        pairs = dict(next(s for s in r.sections if isinstance(s, KeyValue)).pairs)
        self.assertEqual(pairs["Processor"], "Raspberry Pi 4 Model B")
        self.assertIn("2", " ".join(str(v) for v in pairs.values()))


class FlatpakInfo(unittest.TestCase):
    def test_no_name_line_keeps_the_id(self):
        r = software.parse_flatpak_info("org.x.Y", "ID: org.x.Y\nRef: app/org.x.Y/x86_64/stable\n")
        self.assertEqual(r.summary, "org.x.Y")
        self.assertIn(("ID", "org.x.Y"), r.sections[0].pairs)


if __name__ == "__main__":
    unittest.main()
