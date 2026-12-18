"""Phase 6: system package updates on package-based systems (Fedora, Ubuntu, Debian).

These run the normal `pkcon` program (PackageKit's client) as the user. Like `flatpak` and
`rpm-ostree` in Phase 3, it asks its own system service (packagekitd) over D-Bus, and that
service asks Polkit, which shows the desktop's permission prompt. The app never runs as root.

- The read-only check runs `pkcon --plain --noninteractive get-updates`: no permission needed.
- The update runs `pkcon --plain -y update`, never `--noninteractive`, which would also stop
  Polkit from asking (the same reason as Flatpak).
- Image-based systems (Bazzite, Fedora Atomic) and other systems are refused here; they have
  their own operations or none.

Packages are replaced in place. This app cannot undo that, and says so before asking.
pkcon's output format is parsed from its documented plain mode; **not yet checked against a
real Fedora, Ubuntu or Debian system** (Phase 7).
"""
from __future__ import annotations

import hashlib
import re

from lcc.backends.exec import ProgramUnavailable
from lcc.core.model import Effect, KeyValue, Result, RiskLevel, Status, Table
from lcc.core.registry import Category, Operation, Registry, Reversibility
from lcc.operations._common import run_program
from lcc.platform.profiles import PACKAGEKIT, Family, not_package_based_message, profile_for

GET_UPDATES_ARGS = ("--plain", "--noninteractive", "get-updates")
UPDATE_ARGS = ("--plain", "-y", "update")
NOTHING_USEFUL = 5  # pkcon's exit code for "nothing useful was done", e.g. no updates
LONG = 3600

_KINDS = {"security": "Security fix", "bugfix": "Bug fix", "enhancement": "Improvement",
          "important": "Important", "normal": "Normal", "low": "Minor", "blocked": "Held back"}
_LINE = re.compile(r"^\s*([A-Za-z]+)\s+(\S+)(?:\s+\(([^)]*)\))?\s*$")


# ---------------------------------------------------------------- parsing (pure)

def parse_updates(text: str) -> list[tuple[str, str, str]]:
    """Rows of (kind, package, source) from `pkcon --plain get-updates`. Only lines after
    "Results:" count; progress lines before it are ignored. Raises ValueError on a line it
    does not understand, so the result says "could not be understood" instead of guessing."""
    rows: list[tuple[str, str, str]] = []
    seen_results = False
    for line in text.splitlines():
        if not seen_results:
            seen_results = line.strip() == "Results:"
            continue
        if not line.strip():
            continue
        m = _LINE.match(line)
        if not m or m.group(1).lower() not in _KINDS:
            raise ValueError(f"unexpected line: {line[:80]!r}")
        rows.append((_KINDS[m.group(1).lower()], m.group(2), m.group(3) or "—"))
    return rows


def updates_fingerprint(rows: list[tuple[str, str, str]]) -> str:
    return hashlib.sha256("\n".join(sorted(p for _k, p, _s in rows)).encode()).hexdigest()


def _family(ctx) -> Family:
    platform = getattr(ctx, "platform", None)
    return getattr(platform, "family", Family.OTHER)


def _unsupported(ctx) -> Result | None:
    profile = profile_for(_family(ctx))
    if profile.system_updates != PACKAGEKIT:
        return Result(Status.UNSUPPORTED, not_package_based_message(profile))
    return None


def _rows(r) -> list[tuple[str, str, str]]:
    if r.returncode == NOTHING_USEFUL:
        return []
    if not r.ok:
        raise RuntimeError("pkcon could not list updates")
    return parse_updates(r.stdout)


def _table(rows) -> Table:
    return Table("System package updates", ("Kind", "Package", "From"), tuple(rows))


# ---------------------------------------------------------------- read-only check

def run_check(_params, ctx) -> Result:
    if (no := _unsupported(ctx)) is not None:
        return no

    def parse(r) -> Result:
        if r.returncode not in (0, NOTHING_USEFUL):
            return Result(Status.FAILED, "PackageKit reported an error.", raw_output=(r.stderr or r.stdout).strip())
        rows = _rows(r)
        if not rows:
            return Result(Status.OK, "All system packages are up to date (as of the last check for updates).")
        security = sum(1 for k, _p, _s in rows if k == "Security fix")
        summary = f"{len(rows)} system package update(s) available"
        summary += f", {security} of them security fixes." if security else "."
        return Result(Status.WARNING, summary, (_table(rows),))
    return run_program(ctx, "pkcon", GET_UPDATES_ARGS, parse, timeout=120, nonzero_ok=True)


# ---------------------------------------------------------------- update (moderate)

def preview_update(_params, ctx) -> Result:
    if (no := _unsupported(ctx)) is not None:
        return no

    def parse(r) -> Result:
        if r.returncode not in (0, NOTHING_USEFUL):
            return Result(Status.FAILED, "PackageKit could not list updates.", raw_output=(r.stderr or r.stdout).strip())
        rows = _rows(r)
        if not rows:
            return Result(Status.FAILED, "Everything is up to date. There is nothing to install.")
        return Result(Status.WARNING, f"{len(rows)} system package(s) would be updated, in place.", (
            _table(rows),
            KeyValue("What happens", (
                ("How", "Each package is replaced by its newer version while the computer runs."),
                ("Afterwards", "Some programs may need restarting. A restart may be needed for a new "
                               "kernel or system libraries."),
                ("Can it be undone", "Not from this app. Older versions are usually not kept."),
                ("Do not", "Turn the computer off while it runs."),
            ))))
    return run_program(ctx, "pkcon", GET_UPDATES_ARGS, parse, timeout=120, nonzero_ok=True)


def fingerprint_update(_params, ctx) -> str:
    if _unsupported(ctx) is not None:
        raise RuntimeError("not a package-based system")
    return updates_fingerprint(_rows(ctx.executor.run("pkcon", GET_UPDATES_ARGS, timeout=120)))


def run_update(_params, ctx) -> Result:
    if (no := _unsupported(ctx)) is not None:
        return no

    def parse(r) -> Result:
        if r.returncode == NOTHING_USEFUL:
            return Result(Status.OK, "Nothing needed updating.")
        if not r.ok:
            text = (r.stderr or r.stdout).strip()
            if "not authorized" in text.lower() or "authorization" in text.lower():
                return Result(Status.FAILED, "Permission was not given, so nothing was updated.", raw_output=text)
            return Result(Status.FAILED, "PackageKit reported an error. Some packages may have been updated; "
                                         "check for updates again.", raw_output=text)
        return Result(Status.OK, "System packages updated. Restart if the system asks you to.")
    try:
        res = ctx.executor.run("pkcon", UPDATE_ARGS, timeout=LONG)
    except ProgramUnavailable as exc:
        return Result(Status.UNSUPPORTED, f"{exc}.", technical="pkcon " + " ".join(UPDATE_ARGS))
    if res.timed_out:  # pkcon was stopped, but PackageKit's own transaction may still be running
        return Result(Status.UNKNOWN, f"No result after {LONG // 60} minutes. The update may still be "
                                      "running; check for updates again before trying again.",
                      technical=res.describe(), raw_output=res.stdout)
    return run_program(_Replay(res), "pkcon", UPDATE_ARGS, parse, timeout=LONG, nonzero_ok=True)


class _Replay:
    """Hands an already finished run to run_program's usual parsing, without running it again."""

    def __init__(self, res) -> None:
        self.executor = self
        self._res = res

    def run(self, _name, _args, timeout=0):
        return self._res


# ---------------------------------------------------------------- registration

def register(reg: Registry) -> None:
    reg.register(Operation(
        id="software.package_updates", title="Check for System Package Updates", category=Category.SOFTWARE,
        summary="On Fedora, Ubuntu and Debian: lists the system package updates PackageKit knows about.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SOFTWARE,), run=run_check, timeout_s=130,
        technical="pkcon " + " ".join(GET_UPDATES_ARGS),
        keywords=("update", "packages", "apt", "dnf", "packagekit", "security")))
    reg.register(Operation(
        id="maintenance.package_update", title="Update System Packages", category=Category.MAINTENANCE,
        summary="On Fedora, Ubuntu and Debian: installs every available system package update, in place. "
                "Shows the list first and asks before changing anything.",
        risk=RiskLevel.MODERATE, effects=(Effect.CHANGES_PACKAGES, Effect.CONTACTS_INTERNET), run=run_update,
        preview=preview_update, fingerprint=fingerprint_update, timeout_s=LONG,
        reversible=Reversibility.NONE, undo_hint="Not from this app: packages are replaced in place and older "
                                                 "versions are usually not kept.",
        technical="pkcon " + " ".join(UPDATE_ARGS),
        keywords=("update", "upgrade", "packages", "apt", "dnf", "packagekit", "system")))
