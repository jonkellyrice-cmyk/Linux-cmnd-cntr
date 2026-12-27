"""Packaging: the RPM recipe, the COPR hook, the stopgap installer and the build workflow agree with
the project and keep to its rules (manual-only builds, no Polkit policy installed, root-owned code)."""
import re
import shutil
import subprocess
import tomllib
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = (ROOT / "packaging/rpm/linux-command-center.spec").read_text()
APP_ID = "io.github.jonkellyrice.LinuxCommandCenter"
FEDORA_NAMES = {"pyside6": "python3-pyside6", "psutil": "python3-psutil", "jeepney": "python3-jeepney"}


def spec_field(name):
    return re.search(rf"^{name}:\s*(\S+)", SPEC, re.M).group(1)


class RpmRecipe(unittest.TestCase):
    def test_versions_agree(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
        metainfo = ET.parse(ROOT / f"data/{APP_ID}.metainfo.xml").getroot()
        newest = metainfo.find("releases/release").get("version")
        self.assertEqual(spec_field("Version"), project["version"])
        self.assertEqual(newest, project["version"])
        self.assertEqual(spec_field("License"), "GPL-3.0-only")

    def test_every_library_is_required_by_its_fedora_name(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
        requires = set(re.findall(r"^Requires:\s*(\S+)", SPEC, re.M))
        for dep in project["dependencies"]:
            name = re.split(r"[<>=!~ ]", dep, 1)[0].lower()
            self.assertIn(FEDORA_NAMES[name], requires, dep)
        self.assertIn("%{?python_disable_dependency_generator}", SPEC)

    def test_installs_the_launcher_and_listing_from_data(self):
        for name in (f"{APP_ID}.desktop", f"{APP_ID}.metainfo.xml"):
            self.assertTrue((ROOT / "data" / name).exists())
            self.assertIn(f"data/{name}", SPEC)
            self.assertRegex(SPEC, rf"(?m)^%{{_(datadir|metainfodir)}}.*{re.escape(name)}$")

    def test_no_polkit_policy_is_installed(self):
        # The destructive-operation policy waits for the owner's decision (docs/ARCHITECTURE.md).
        self.assertNotIn(".policy", re.sub(r"(?m)^#.*$", "", SPEC))
        self.assertNotIn("polkit-1", SPEC)

    def test_pyproject_builds_with_older_setuptools(self):
        # Fedora 41/42 ship setuptools 69-74, which reject a plain-string license (PEP 639, setuptools 77).
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
        self.assertNotIsInstance(project.get("license"), str)

    def test_copr_hook_uses_this_spec(self):
        makefile = (ROOT / ".copr/Makefile").read_text()
        self.assertIn("packaging/rpm/linux-command-center.spec", makefile)
        self.assertIn("Linux-cmnd-cntr-$(VERSION)", makefile)
        self.assertIn("Source0:        Linux-cmnd-cntr-%{version}.tar.gz", SPEC)
        self.assertIn("%autosetup -n Linux-cmnd-cntr-%{version}", SPEC)

    @unittest.skipUnless(shutil.which("rpmspec"), "rpmspec not installed")
    def test_spec_parses(self):
        out = subprocess.run(["rpmspec", "-q", "--srpm", "--qf", "%{name}-%{version}", str(ROOT / "packaging/rpm/linux-command-center.spec")],
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.strip(), f"linux-command-center-{spec_field('Version')}")


class LauncherFiles(unittest.TestCase):
    def test_desktop_entry(self):
        text = (ROOT / f"data/{APP_ID}.desktop").read_text()
        self.assertIn("Exec=linux-command-center\n", text)
        self.assertIn("Categories=System;Monitor;\n", text)  # one main category, so it is listed once

    def test_listing_no_longer_says_read_only(self):
        text = (ROOT / f"data/{APP_ID}.metainfo.xml").read_text()
        self.assertNotIn("This version is read-only", text)

    @unittest.skipUnless(shutil.which("desktop-file-validate"), "desktop-file-utils not installed")
    def test_desktop_file_is_valid(self):
        res = subprocess.run(["desktop-file-validate", str(ROOT / f"data/{APP_ID}.desktop")], capture_output=True, text=True)
        self.assertEqual((res.returncode, res.stdout.strip()), (0, ""))


class StopgapInstaller(unittest.TestCase):
    def script(self, name):
        return (ROOT / "packaging" / name).read_text()

    def test_scripts_are_strict_and_need_root(self):
        for name in ("install.sh", "uninstall.sh"):
            text = self.script(name)
            self.assertTrue(text.startswith("#!/usr/bin/env bash\n"), name)
            self.assertIn("set -euo pipefail", text)
            self.assertIn('[ "$(id -u)" -eq 0 ]', text)
            self.assertTrue((ROOT / "packaging" / name).stat().st_mode & 0o111, f"{name} is not executable")

    def test_fixed_places_only(self):
        for name in ("install.sh", "uninstall.sh"):
            text = self.script(name)
            self.assertIn("PREFIX=/usr/local\n", text)
            self.assertIn('APP_DIR="$PREFIX/lib/linux-command-center"', text)
            for line in text.splitlines():
                if re.match(r"\s*rm -rf", line):
                    self.assertEqual(line.strip(), 'rm -rf -- "$APP_DIR"', name)
                if "rm -rf" in line and not re.match(r"\s*rm -rf", line):
                    self.assertIn(line.strip(), ("trap 'rm -rf -- \"$WORK\"' EXIT",
                                                 "find \"$WORK/lcc\" -name __pycache__ -prune -exec rm -rf -- {} +"), name)
            for forbidden in ("curl", "wget", "eval ", "sudo ", "polkit-1", "systemctl", "/etc/"):
                code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(("#", "echo", "fail", "[")))
                self.assertNotIn(forbidden, code, f"{name}: {forbidden}")

    def test_installed_code_is_root_owned_and_not_writable_by_others(self):
        text = self.script("install.sh")
        self.assertIn("umask 022", text)
        self.assertIn('chown -R root:root -- "$APP_DIR"', text)
        self.assertIn('chmod -R go-w -- "$APP_DIR"', text)

    def test_builds_from_a_private_copy_not_the_checkout(self):
        text = self.script("install.sh")
        self.assertIn('WORK="$(mktemp -d)"', text)
        self.assertIn('pip install --quiet --disable-pip-version-check --no-cache-dir -- "$WORK"', text)
        self.assertNotIn('-- "$SRC"\n', text)

    def test_refuses_next_to_the_rpm(self):
        self.assertIn("rpm -q linux-command-center", self.script("install.sh"))

    @unittest.skipUnless(shutil.which("bash"), "bash not installed")
    def test_syntax(self):
        for name in ("install.sh", "uninstall.sh"):
            subprocess.run(["bash", "-n", str(ROOT / "packaging" / name)], check=True)

    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck not installed")
    def test_shellcheck(self):
        subprocess.run(["shellcheck", str(ROOT / "packaging/install.sh"), str(ROOT / "packaging/uninstall.sh")],
                       check=True, capture_output=True)


class BuildWorkflow(unittest.TestCase):
    def test_every_workflow_is_manual_only(self):
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            text = path.read_text()
            on = text.split("\non:", 1)[1].split("\n\n", 1)[0]
            self.assertEqual(on.strip(), "workflow_dispatch:", path.name)

    def test_rpm_build_publishes_nothing(self):
        text = (ROOT / ".github/workflows/build-rpm.yml").read_text()
        self.assertIn("contents: read", text)
        for forbidden in ("contents: write", "gh release", "copr-cli", "secrets."):
            self.assertNotIn(forbidden, text)


if __name__ == "__main__":
    unittest.main()
