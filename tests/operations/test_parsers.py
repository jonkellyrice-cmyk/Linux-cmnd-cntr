import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path

from lcc.backends.procfs import FileSource
from lcc.core.model import Gauge, KeyValue, Result, Status, Table
from lcc.operations import gpu, hardware, network, processes, software, storage, system

FIX = Path(__file__).resolve().parent.parent / "fixtures"


def fixture(name: str) -> str:
    return (FIX / name).read_text()


def table(result: Result, index: int = 0) -> Table:
    return [s for s in result.sections if isinstance(s, Table)][index]


def kv(result: Result, index: int = 0) -> dict:
    return dict([s for s in result.sections if isinstance(s, KeyValue)][index].pairs)


class Storage(unittest.TestCase):
    def test_lsblk(self):
        r = storage.parse_lsblk(fixture("lsblk.json"))
        self.assertIs(r.status, Status.OK)
        self.assertIn("3 drives", r.summary)
        self.assertIn("1 virtual", r.summary)  # zram hidden
        t = table(r)
        names = [row[0].strip(" └") for row in t.rows]
        self.assertIn("nvme0n1", names)
        self.assertIn("luks-0a1b", names)
        self.assertNotIn("zram0", names)
        usb = next(row for row in t.rows if row[0] == "sdb")
        self.assertEqual(usb[1], "Removable drive")
        self.assertEqual(usb[3], "31.0 GB")
        luks = next(row for row in t.rows if "luks" in row[0])
        self.assertIn("(+2 more)", luks[5])

    def test_lsblk_garbage(self):
        with self.assertRaises(ValueError):
            storage.parse_lsblk("not json")

    def test_free_space_thresholds(self):
        r = storage.build_free_space([("/", "/dev/a", "btrfs", 100, 50, 50)])
        self.assertIs(r.status, Status.OK)
        r = storage.build_free_space([("/", "/dev/a", "btrfs", 100, 50, 50), ("/g", "/dev/b", "ext4", 100, 95, 5)])
        self.assertIs(r.status, Status.WARNING)
        r = storage.build_free_space([("/g", "/dev/b", "ext4", 100, 99, 1)])
        self.assertIs(r.status, Status.FAILED)
        self.assertIs(storage.build_free_space([]).status, Status.UNKNOWN)
        self.assertTrue(any(isinstance(s, Gauge) for s in r.sections))

    def test_mountinfo(self):
        r = storage.parse_mountinfo(fixture("mountinfo.txt"))
        mounts = {row[0]: row for row in table(r).rows}
        self.assertNotIn("/proc", mounts)
        self.assertNotIn("/", mounts)  # composefs is virtual
        self.assertIn("/run/media/system/My Games", mounts)  # \040 unescaped
        self.assertEqual(mounts["/var"][1], "/dev/mapper/luks-0a1b [/var]")
        self.assertEqual(mounts["/boot/efi"][3], "Read-write")

    def test_health(self):
        objs = {
            "/org/freedesktop/UDisks2/drives/A": {
                storage._DRIVE: {"Model": "Samsung SSD 870", "Serial": "S1", "Size": 2_000_000_000_000},
                storage._ATA: {"SmartSupported": True, "SmartEnabled": True, "SmartUpdated": 1, "SmartFailing": False,
                               "SmartNumAttributesFailing": 0, "SmartNumBadSectors": 0,
                               "SmartTemperature": 308.15, "SmartPowerOnSeconds": 7200}},
            "/org/freedesktop/UDisks2/drives/B": {
                storage._DRIVE: {"Model": "980 PRO", "Serial": "S2", "Size": 1_000_000_000_000},
                storage._NVME: {"SmartUpdated": 1, "SmartCriticalWarning": [], "SmartTemperature": 318,
                                "SmartPowerOnHours": 100}},
            "/org/freedesktop/UDisks2/drives/C": {storage._DRIVE: {"Model": "Ultra Fit", "Serial": "", "Size": 0}},
            "/org/freedesktop/UDisks2/block_devices/sda": {"org.freedesktop.UDisks2.Block": {}},
        }
        r = storage.build_health(objs)
        rows = {row[0]: row for row in table(r).rows}
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows["Samsung SSD 870"][3], "Good")
        self.assertEqual(rows["Samsung SSD 870"][4], "35 °C")
        self.assertEqual(rows["980 PRO"][4], "45 °C")
        self.assertIs(r.status, Status.OK)
        self.assertIn("some drives do not report", r.summary)

    def test_health_failing_and_warnings(self):
        base = {storage._DRIVE: {"Model": "X"}}
        failing = {**base, storage._ATA: {"SmartSupported": True, "SmartEnabled": True, "SmartUpdated": 1,
                                          "SmartFailing": True}}
        self.assertIs(storage.build_health({"/a": failing}).status, Status.FAILED)
        nvme = {**base, storage._NVME: {"SmartUpdated": 1, "SmartCriticalWarning": ["spare", "temperature"]}}
        r = storage.build_health({"/a": nvme})
        self.assertIs(r.status, Status.FAILED)
        self.assertIn("spare", table(r).rows[0][3])
        self.assertIn("X (—): Critical warning: spare, temperature", r.summary)  # names the drive
        not_yet = {**base, storage._ATA: {"SmartSupported": True, "SmartEnabled": True, "SmartUpdated": 0}}
        self.assertIs(storage.build_health({"/a": not_yet}).status, Status.UNKNOWN)


class Hardware(unittest.TestCase):
    def test_cpuinfo(self):
        r = hardware.parse_cpuinfo(fixture("cpuinfo.txt"))
        d = kv(r)
        self.assertEqual(d["Manufacturer"], "AMD")
        self.assertEqual(d["Physical cores"], "2")
        self.assertEqual(d["Threads (logical processors)"], "3")
        self.assertEqual(d["Hardware virtualization"], "Supported")

    def test_meminfo_high_usage_warns(self):
        r = hardware.parse_meminfo(fixture("meminfo.txt"))
        self.assertIs(r.status, Status.WARNING)  # 94% used
        self.assertEqual(kv(r)["Swap"], "8.0 GiB")

    def _sysfs(self, d):
        def w(rel, text):
            p = Path(d, rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        w("sys/class/hwmon/hwmon0/name", "k10temp\n")
        w("sys/class/hwmon/hwmon0/temp1_input", "55250\n")
        w("sys/class/hwmon/hwmon0/temp1_label", "Tctl\n")
        w("sys/class/hwmon/hwmon1/name", "nvme\n")
        w("sys/class/hwmon/hwmon1/temp1_input", "81000\n")
        w("sys/class/hwmon/hwmon1/temp1_crit", "84850\n")
        w("sys/bus/usb/devices/usb1/idVendor", "1d6b\n")
        w("sys/bus/usb/devices/usb1/idProduct", "0002\n")
        w("sys/bus/usb/devices/1-2/idVendor", "045e\n")
        w("sys/bus/usb/devices/1-2/idProduct", "0b12\n")
        w("sys/bus/usb/devices/1-2/product", "Xbox Wireless Controller\n")
        w("sys/bus/usb/devices/1-2/manufacturer", "Microsoft\n")
        w("sys/bus/usb/devices/1-2/speed", "12\n")
        w("sys/bus/usb/devices/1-2:1.0/idVendor", "045e\n")
        w("sys/class/drm/card1/device/vendor", "0x10de\n")
        w("sys/class/drm/card1/device/device", "0x2786\n")
        w("sys/class/drm/card1/device/boot_vga", "1\n")
        os.makedirs(Path(d, "sys/bus/pci/drivers/nvidia"), exist_ok=True)
        os.symlink(Path(d, "sys/bus/pci/drivers/nvidia"), Path(d, "sys/class/drm/card1/device/driver"))
        w("sys/class/drm/card0/device/vendor", "0x1002\n")
        w("sys/class/drm/card0/device/device", "0x164e\n")
        w("sys/class/drm/card1-HDMI-A-1/status", "connected\n")
        return FileSource(d)

    def test_temperatures(self):
        with tempfile.TemporaryDirectory() as d:
            r = hardware.build_temperatures(hardware.read_hwmon(self._sysfs(d)))
        rows = table(r).rows
        self.assertEqual(rows[0][0], "AMD processor")
        self.assertEqual(rows[0][2], "55 °C")
        self.assertIs(r.status, Status.FAILED)  # nvme 81 °C, critical 84.85 °C
        self.assertIn("NVMe drive", r.summary)  # names the hot part
        self.assertIn("81 °C", r.summary)
        warm = hardware.build_temperatures([("amdgpu", "edge", 92.0, None), ("k10temp", "Tctl", 50.0, None)])
        self.assertEqual(warm.summary, "Running hot: AMD graphics (edge) at 92 °C.")
        self.assertIs(hardware.build_temperatures([]).status, Status.UNSUPPORTED)

    def test_usb(self):
        with tempfile.TemporaryDirectory() as d:
            r = hardware.build_usb(hardware.read_usb(self._sysfs(d)))
        self.assertEqual(table(r).rows, (("Xbox Wireless Controller", "Microsoft", "USB 1", "1-2", "045e:0b12"),))

    def test_gpus(self):
        with tempfile.TemporaryDirectory() as d:
            r = gpu.build_gpus(gpu.read_gpus(self._sysfs(d)))
        rows = {row[0]: row for row in table(r).rows}
        self.assertEqual(set(rows), {"NVIDIA", "AMD"})  # connector entry skipped
        self.assertEqual(rows["NVIDIA"][2], "NVIDIA proprietary driver")
        self.assertEqual(rows["NVIDIA"][3], "Yes")
        self.assertEqual(rows["AMD"][2], "No driver loaded")
        self.assertIs(r.status, Status.WARNING)


class Graphics(unittest.TestCase):
    def test_nvidia_smi(self):
        r = gpu.parse_nvidia_smi(fixture("nvidia_smi.csv"))
        self.assertIs(r.status, Status.OK)
        d = kv(r)
        self.assertEqual(d["Driver version"], "565.77")
        self.assertEqual(d["Temperature"], "47 °C")
        self.assertEqual(d["Video memory"], "1180 MiB used of 12282 MiB")
        self.assertIn("565.77", r.summary)

    def test_nvidia_not_supported_fields(self):
        line = "Quadro, 550.1, [N/A], [N/A], 10, 100, [N/A], [N/A], P0, [N/A]\n"
        d = kv(gpu.parse_nvidia_smi(line))
        self.assertEqual(d["Temperature"], "Not reported")
        self.assertEqual(d["Fan"], "Not reported")

    def test_nvidia_hot(self):
        line = "RTX, 550.1, 91, 99, 10, 100, 300, 320, P0, 100\n"
        self.assertIs(gpu.parse_nvidia_smi(line).status, Status.WARNING)

    def test_nvidia_bad_output(self):
        for bad in ("", "only, three, fields\n"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                gpu.parse_nvidia_smi(bad)


class Processes(unittest.TestCase):
    procs = [
        {"pid": 1, "name": "systemd", "user": "root", "status": "sleeping", "cpu": 0.0, "rss": 10_000_000},
        {"pid": 900, "name": "steam", "user": "u", "status": "running", "cpu": 35.0, "rss": 900_000_000},
        {"pid": 901, "name": "defunct", "user": "u", "status": "zombie", "cpu": 0.0, "rss": 0},
    ]

    def test_list(self):
        r = processes.build_list(self.procs)
        self.assertIn("1 ended task", r.summary)
        self.assertEqual(table(r).rows[0][0], "defunct")

    def test_top(self):
        r = processes.build_top(self.procs)
        self.assertIn("steam", r.summary)
        self.assertEqual(table(r, 1).rows[0][0], "steam")


class Network(unittest.TestCase):
    def test_adapters(self):
        r = network.build_adapters(fixture("ip_addr.json"))
        rows = {row[0]: row for row in table(r).rows}
        self.assertEqual(set(rows), {"enp5s0", "wlp4s0"})
        self.assertEqual(rows["wlp4s0"][1], "Wi-Fi")
        self.assertEqual(rows["wlp4s0"][2], "Connected")
        self.assertEqual(rows["enp5s0"][2], "Cable unplugged / not connected")
        self.assertIs(r.status, Status.OK)
        self.assertIn("2 internal/virtual", r.summary)

    def test_ip(self):
        r = network.build_ip(fixture("ip_addr.json"))
        self.assertIn("192.168.1.42", r.summary)
        scopes = {row[2]: row[3] for row in table(r).rows}
        self.assertEqual(scopes["192.168.1.42/24"], "Home/office network")
        self.assertEqual(scopes["fe80::1c2:3d4/64"], "Local link only")

    def test_dns_plain(self):
        r = network.build_dns("# c\nnameserver 1.1.1.1\nnameserver 9.9.9.9 # x\nsearch lan\n", None, "no bus")
        self.assertEqual([row[0] for row in table(r).rows], ["1.1.1.1", "9.9.9.9"])
        self.assertEqual(kv(r)["Search domains"], "lan")

    def test_dns_resolved(self):
        entries = [(0, 2, [1, 1, 1, 1]), (3, 10, list(bytes(16)))]
        r = network.build_dns("nameserver 127.0.0.53\n", entries, None)
        self.assertEqual(table(r).rows, (("1.1.1.1", "All connections"), ("::", "Adapter #3")))

    def test_dns_resolved_unreachable(self):
        r = network.build_dns("nameserver 127.0.0.53\n", None, "no bus")
        self.assertIs(r.status, Status.UNKNOWN)

    def test_connectivity(self):
        self.assertIs(network.build_connectivity(4, True).status, Status.OK)
        self.assertIs(network.build_connectivity(2, True).status, Status.WARNING)
        self.assertIs(network.build_connectivity(1, True).status, Status.FAILED)
        self.assertIs(network.build_connectivity(99, None).status, Status.UNKNOWN)


class System(unittest.TestCase):
    def test_rpm_ostree(self):
        r = system.parse_rpm_ostree(fixture("rpm_ostree_status.json"))
        roles = [row[0] for row in table(r).rows]
        self.assertEqual(roles, ["Installed, starts after restart", "Running now", "Previous (can roll back to this)"])
        self.assertIn("42.20261208", r.summary)
        self.assertIn("after the next restart", r.summary)
        self.assertEqual(table(r).rows[1][3], "ghcr.io/ublue-os/bazzite-nvidia:stable")
        self.assertEqual(table(r).rows[2][4], "kept permanently")

    def test_journal(self):
        r = system.parse_journal(fixture("journal.jsonl"))
        rows = table(r).rows
        self.assertEqual(rows[0][2], "kwin_wayland")  # newest first
        self.assertEqual(rows[1][1], "Error")
        self.assertIn("Bad", rows[1][3])  # byte-array message decoded
        self.assertIs(r.status, Status.WARNING)
        self.assertIs(system.parse_journal("").status, Status.OK)

    def test_uptime(self):
        now = dt.datetime(2026, 12, 18, 12, 0)
        self.assertIs(system.build_uptime("3600.5 100.0\n", now).status, Status.OK)
        self.assertIs(system.build_uptime(f"{40 * 86400} 1\n", now).status, Status.WARNING)

    def test_about(self):
        r = system.build_about({"PRETTY_NAME": "Bazzite 42", "VARIANT": "KDE"}, "6.17", "pc", "KDE", True, 2 ** 34)
        d = kv(r)
        self.assertTrue(d["Update style"].startswith("Image-based"))
        self.assertEqual(d["Memory"], "16.0 GiB")

    def test_failed_units(self):
        units = [("foo.service", "Foo", "loaded", "failed", "failed", "", "/o", 0, "", "/")]
        r = system.build_failed_units(units)
        self.assertIs(r.status, Status.WARNING)
        self.assertIs(system.build_failed_units([]).status, Status.OK)


class Software(unittest.TestCase):
    def test_flatpak_list(self):
        r = software.parse_flatpak_list(fixture("flatpak_list.tsv"))
        rows = table(r).rows
        self.assertEqual([row[0] for row in rows], ["Firefox", "ProtonUp-Qt", "Steam"])
        self.assertEqual(rows[1][2], "—")
        self.assertEqual(rows[1][4], "Just me")

    def test_updates(self):
        os_info = system.parse_rpm_ostree(fixture("rpm_ostree_status.json"))
        r = software.build_updates(os_info, [("Firefox", "org.mozilla.firefox", "134.0")], None)
        self.assertIs(r.status, Status.WARNING)
        self.assertEqual(kv(r)["System update"], "Installed; restart to use it")
        r = software.build_updates(None, [], None)
        self.assertIs(r.status, Status.OK)
        r = software.build_updates(None, None, "network unreachable")
        self.assertIs(r.status, Status.UNKNOWN)


if __name__ == "__main__":
    unittest.main()
