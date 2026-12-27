"""Phase 6: system package updates on package-based systems (Fedora, Ubuntu, Debian). Read-only.

This runs the normal `pkcon` program (PackageKit's client) as the user:
`pkcon --plain --noninteractive get-updates`, which needs no permission and changes nothing.

There is deliberately **no** "install package updates" operation yet. In pkcon, `-y` is the
same option as `--noninteractive`: it stops Polkit from asking for permission and skips the
step that lists packages to be removed. So pkcon cannot do a confirmed, previewed update the
way this app requires. Doing it properly means calling PackageKit's D-Bus API with a simulated
transaction first (to show removals), which needs testing on real systems (Phase 7).

Image-based systems (Bazzite, Fedora Atomic) and other systems are refused here. pkcon's output
is parsed from its documented plain mode; **not yet checked against a real Fedora, Ubuntu or
Debian system** (Phase 7).
"""
from __future__ import annotations

import re

from lcc.core.model import Effect, Result, RiskLevel, Status, Table
from lcc.core.registry import Category, Operation, Registry
from lcc.operations._common import run_program
from lcc.platform.profiles import PACKAGEKIT, Family, not_package_based_message, profile_for

PROGRAM = "pkcon"  # for the self-test's "is it installed" check; runs below name it directly
INSTALL_PACKAGE = "packagekit-tools"  # where Debian and Ubuntu ship it
GET_UPDATES_ARGS = ("--plain", "--noninteractive", "get-updates")
NOTHING_USEFUL = 5  # pkcon's exit code for "nothing useful was done", e.g. no updates

_KINDS = {"security": "Security fix", "bug fix": "Bug fix", "bugfix": "Bug fix", "enhancement": "Improvement",
          "important": "Important", "critical": "Important", "normal": "Normal", "low": "Minor",
          "available": "Normal", "blocked": "Held back"}
HELD_BACK = "Held back"  # listed, but an update would not install it
# The kind is everything before the first tab (it can be two words, e.g. "Bug fix").
_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z ]*?)(?:\t+|\s{2,})\s*(\S+)(?:\s+\(([^)]*)\))?\s*$")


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
        kind = m.group(1).strip().lower() if m else ""
        if kind not in _KINDS:
            raise ValueError(f"unexpected line: {line[:80]!r}")
        rows.append((_KINDS[kind], m.group(2), m.group(3) or "—"))
    if not seen_results:  # never "up to date" from output that said nothing
        raise ValueError("pkcon printed no results")
    return rows


def pending_count(rows) -> int:
    """Updates that would actually install: held-back ones do not count."""
    return sum(1 for k, _p, _s in rows if k != HELD_BACK)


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
        pending = pending_count(rows)
        held = len(rows) - pending
        if not pending:
            note = f" {held} update(s) are held back." if held else ""
            return Result(Status.OK, "All system packages are up to date (as of the last check for updates)." + note,
                          (_table(rows),) if rows else ())
        security = sum(1 for k, _p, _s in rows if k == "Security fix")
        summary = f"{pending} system package update(s) available"
        summary += f", {security} of them security fixes." if security else "."
        if held:
            summary += f" {held} more are held back."
        return Result(Status.WARNING, summary, (_table(rows),))
    return run_program(ctx, "pkcon", GET_UPDATES_ARGS, parse, timeout=120, nonzero_ok=True)


# ---------------------------------------------------------------- registration

def register(reg: Registry) -> None:
    reg.register(Operation(
        id="software.package_updates", title="Check for System Package Updates", category=Category.SOFTWARE,
        summary="On Fedora, Ubuntu and Debian: lists the system package updates PackageKit knows about.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_SOFTWARE,), run=run_check, timeout_s=130,
        technical="pkcon " + " ".join(GET_UPDATES_ARGS),
        keywords=("update", "packages", "apt", "dnf", "packagekit", "security")))
