"""Phase 6: which family of Linux the app is on. os-release samples are hand-written from each
distribution's published format; none was captured from a real machine."""
import unittest

from lcc.platform.detect import detect, parse_os_release
from lcc.platform.profiles import PACKAGEKIT, PROFILES, RPM_OSTREE, Family, classify, profile_for

SAMPLES = {
    "bazzite": ('ID=bazzite\nID_LIKE="fedora"\nVARIANT_ID=bazzite\nPRETTY_NAME="Bazzite 41"\n', True,
                Family.BAZZITE),
    "silverblue": ('ID=fedora\nVARIANT_ID=silverblue\nPRETTY_NAME="Fedora Linux 41 (Silverblue)"\n', True,
                   Family.FEDORA_ATOMIC),
    "kinoite": ('ID=fedora\nVARIANT_ID=kinoite\n', True, Family.FEDORA_ATOMIC),
    "workstation": ('ID=fedora\nVARIANT_ID=workstation\n', False, Family.FEDORA),
    "ubuntu": ('NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\nVERSION_ID="24.04"\n', False, Family.UBUNTU),
    "mint": ('ID=linuxmint\nID_LIKE="ubuntu debian"\n', False, Family.UBUNTU),
    "debian": ('ID=debian\nVERSION_ID="12"\n', False, Family.DEBIAN),
    "arch": ('ID=arch\n', False, Family.OTHER),
    # Fedora-like but not Fedora: out of scope, so no assumptions (review of Phase 6).
    "rocky": ('ID="rocky"\nID_LIKE="rhel centos fedora"\n', False, Family.OTHER),
    "centos": ('ID="centos"\nID_LIKE="rhel fedora"\n', False, Family.OTHER),
    # Fedora Atomic derivatives (e.g. Universal Blue images) use rpm-ostree too.
    "aurora": ('ID=aurora\nID_LIKE="fedora"\n', True, Family.FEDORA_ATOMIC),
    "bazzite-derivative": ('ID=mybazzite\nID_LIKE="bazzite fedora"\n', True, Family.BAZZITE),
    "opensuse": ('ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n', False, Family.OTHER),
    "empty": ('', False, Family.OTHER),
    # Image-based but not Fedora: make no assumptions.
    "ostree-other": ('ID=endless\nID_LIKE=debian\n', True, Family.OTHER),
    # Claims Bazzite but is not image-based: not the reference system, so nothing is assumed.
    "fake-bazzite": ('ID=bazzite\n', False, Family.OTHER),
}


class Files:
    def __init__(self, files):
        self.files = files

    def read(self, path):
        return self.files.get(path)


class Classify(unittest.TestCase):
    def test_samples(self):
        for name, (text, booted, family) in SAMPLES.items():
            with self.subTest(name=name):
                self.assertIs(classify(parse_os_release(text), booted), family)

    def test_detect_fills_the_family(self):
        files = {"etc/os-release": SAMPLES["bazzite"][0], "run/ostree-booted": ""}
        p = detect(Files(files), env={})
        self.assertIs(p.family, Family.BAZZITE)
        self.assertTrue(p.profile.reference)
        self.assertIs(detect(Files({"etc/os-release": SAMPLES["debian"][0]}), env={}).family, Family.DEBIAN)

    def test_update_tool_per_family(self):
        self.assertEqual({f for f, p in PROFILES.items() if p.system_updates == RPM_OSTREE},
                         {Family.BAZZITE, Family.FEDORA_ATOMIC})
        self.assertEqual({f for f, p in PROFILES.items() if p.system_updates == PACKAGEKIT},
                         {Family.FEDORA, Family.UBUNTU, Family.DEBIAN})
        self.assertIsNone(profile_for(Family.OTHER).system_updates)
        self.assertEqual([f for f, p in PROFILES.items() if p.reference], [Family.BAZZITE])

    def test_every_family_has_a_profile(self):
        self.assertEqual(set(PROFILES), set(Family))


if __name__ == "__main__":
    unittest.main()
