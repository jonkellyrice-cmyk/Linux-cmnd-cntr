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
            name = re.split(r"[<>=!~ ]", dep, maxsplit=1)[0].lower()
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
        self.assertIn("Linux-cmnd-cntr-$$version", makefile)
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
        allowed_rm = {
            'rm -rf -- "$NEW_DIR"', 'rm -rf -- "$OLD_DIR"', 'rm -rf -- "$APP_DIR" "$APP_DIR.new" "$APP_DIR.old"',
            "trap 'rm -rf -- \"$WORK\" \"$NEW_DIR\"' EXIT",
            'find "$WORK/src/lcc" -name __pycache__ -prune -exec rm -rf -- {} +',
        }
        for name in ("install.sh", "uninstall.sh"):
            text = self.script(name)
            self.assertIn("PREFIX=/usr/local\n", text)
            self.assertIn('APP_DIR="$PREFIX/lib/linux-command-center"', text)
            for line in text.splitlines():
                if "rm -rf" in line:
                    self.assertIn(line.strip(), allowed_rm, name)
            code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(("#", "echo", "fail", "[")))
            for forbidden in ("curl", "wget", "eval ", "sudo ", "polkit-1", "systemctl", "/etc/"):
                self.assertNotIn(forbidden, code, f"{name}: {forbidden}")

    def test_installed_code_is_root_owned_and_not_writable_by_others(self):
        text = self.script("install.sh")
        self.assertIn("umask 022", text)
        self.assertIn('chown -R root:root -- "$NEW_DIR"', text)
        self.assertIn('chmod -R go-w -- "$NEW_DIR"', text)

    def test_builds_from_a_private_copy_and_refuses_links(self):
        text = self.script("install.sh")
        self.assertIn('WORK="$(mktemp -d)"', text)
        self.assertIn('find "$WORK/src" ! -type f ! -type d -print -quit', text)
        self.assertLess(text.index("! -type f ! -type d"), text.index("--require-hashes"))
        self.assertIn('install --no-deps --no-build-isolation --no-index -- "$WORK/src"', text)

    def test_libraries_are_exact_hash_checked_wheels(self):
        text = self.script("install.sh")
        self.assertIn("--isolated", text)  # pip ignores PIP_* settings passed through sudo
        self.assertIn('install --require-hashes --only-binary=:all: -r "$WORK/src/packaging/requirements.lock"', text)
        lock = (ROOT / "packaging/requirements.lock").read_text()
        pins = re.findall(r"(?m)^([A-Za-z0-9_.-]+)==(\S+) \\$", lock)
        self.assertEqual({n.lower() for n, _ in pins},
                         {"jeepney", "psutil", "pyside6_essentials", "shiboken6", "setuptools", "wheel"})
        for block in filter(None, re.split(r"(?m)^(?=[A-Za-z])", lock.split("\n\n", 1)[1])):
            self.assertRegex(block, r"--hash=sha256:[0-9a-f]{64}", block[:40])

    def test_old_copy_survives_a_failed_update(self):
        text = self.script("install.sh")
        build, swap = text.index('python3 -m venv -- "$NEW_DIR/venv"'), text.index('mv -- "$NEW_DIR" "$APP_DIR"')
        self.assertLess(build, swap)
        self.assertNotIn('rm -rf -- "$APP_DIR"\n', text)

    def test_launcher_is_marked_and_foreign_files_are_left_alone(self):
        install, uninstall = self.script("install.sh"), self.script("uninstall.sh")
        mark = 'MARK="# linux-command-center stopgap launcher"'
        self.assertIn(mark, install)
        self.assertIn(mark, uninstall)
        self.assertIn('grep -qxF "$MARK" "$BIN"', install)
        self.assertIn('grep -qxF "$MARK" "$BIN"', uninstall)
        self.assertIn("the system's Python changed since it was installed", install)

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


def workflow_triggers(text):
    """The keys under a workflow's top-level `on:`, read line by line (no YAML library needed).
    Blank lines and comments do not end the block; only a line back at the left margin does."""
    lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    for i, line in enumerate(lines):
        m = re.match(r"""^(on|"on"|'on'):(.*)$""", line)
        if not m:
            continue
        inline = m.group(2).split("#")[0].strip()
        if inline:
            return set(re.findall(r"[A-Za-z_]+", inline))
        body = []
        for nxt in lines[i + 1:]:
            if not nxt[0].isspace():
                break
            body.append(nxt)
        if not body:
            return set()
        indent = len(body[0]) - len(body[0].lstrip())
        return {re.match(r"\s*([A-Za-z_]+)", l).group(1) for l in body if len(l) - len(l.lstrip()) == indent}
    return set()


class BuildWorkflow(unittest.TestCase):
    def workflows(self):
        folder = ROOT / ".github/workflows"
        return sorted(folder.glob("*.yml")) + sorted(folder.glob("*.yaml"))

    def test_every_workflow_is_manual_only(self):
        self.assertTrue(self.workflows())
        for path in self.workflows():
            self.assertEqual(workflow_triggers(path.read_text()), {"workflow_dispatch"}, path.name)

    def test_trigger_reader_is_not_fooled(self):
        sneaky = "on:\n  workflow_dispatch:\n\n  push:\n    branches: [main]\njobs: {}\n"
        self.assertEqual(workflow_triggers(sneaky), {"workflow_dispatch", "push"})
        self.assertEqual(workflow_triggers("on: [push, workflow_dispatch]\n"), {"push", "workflow_dispatch"})
        self.assertEqual(workflow_triggers("on: workflow_dispatch\n"), {"workflow_dispatch"})

    def test_rpm_build_publishes_nothing(self):
        text = (ROOT / ".github/workflows/build-rpm.yml").read_text()
        self.assertIn("contents: read", text)
        self.assertIn("persist-credentials: false", text)
        for forbidden in ("contents: write", "gh release", "copr-cli", "secrets."):
            self.assertNotIn(forbidden, text)

    def test_rpm_build_installs_everything_the_recipe_needs(self):  # audit 2026-12-27
        text = (ROOT / ".github/workflows/build-rpm.yml").read_text()
        install = re.search(r"dnf -y install git make (.*?)\n\n", text, re.S).group(1).split()
        needed = re.findall(r"(?m)^BuildRequires:\s*(\S+)", SPEC)
        self.assertTrue(needed)
        self.assertEqual([n for n in needed if n not in install], [])

    def test_rpm_build_targets_a_current_fedora(self):
        text = (ROOT / ".github/workflows/build-rpm.yml").read_text()
        versions = re.search(r"fedora: \[(.*?)\]", text).group(1)
        self.assertIn('"latest"', versions)

    def test_rpm_build_tells_a_crash_from_problems(self):
        text = (ROOT / ".github/workflows/build-rpm.yml").read_text()
        self.assertIn('[ "$code" -eq 0 ] || [ "$code" -eq 1 ]', text)
        self.assertIn('grep -q "^# Linux Command Center: self-test report" report.md', text)


class RpmOwnsItsFiles(unittest.TestCase):
    def test_pip_cannot_uninstall_the_package(self):
        self.assertIn('rm -f "$distinfo/direct_url.json" "$distinfo/RECORD" "$distinfo/REQUESTED"', SPEC)
        self.assertIn('echo rpm > "$distinfo/INSTALLER"', SPEC)

    def test_description_lines_fit_rpmlint(self):
        desc = SPEC.split("%description\n", 1)[1].split("\n%prep", 1)[0]
        for line in desc.splitlines():
            self.assertLessEqual(len(line), 79, line)


if __name__ == "__main__":
    unittest.main()
