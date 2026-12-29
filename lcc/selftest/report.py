"""Phase 7: the self-test's report, as plain Markdown to copy and paste. Pure.

Personal details are hidden by default (computer name, user name, home folder, network
addresses), so the report can be pasted anywhere.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

WORKS, WARN, FAILED, NOT_HERE, UNKNOWN, SKIPPED = "works", "warn", "failed", "not-here", "unknown", "skipped"
# Words only: the app shows the report in a fixed-width font that has no emoji.
MARK = {WORKS: "Works", WARN: "Works, with a warning", FAILED: "FAILED", NOT_HERE: "Not on this computer",
        UNKNOWN: "Unclear", SKIPPED: "Not checked"}
PROBLEMS = (FAILED, UNKNOWN)
DETAIL_LINES = 15


@dataclass(frozen=True)
class Check:
    section: str
    name: str
    outcome: str
    why: str
    seconds: float = 0.0
    detail: str = ""  # technical details, shown only for problems


@dataclass
class Report:
    started: str
    facts: list[tuple[str, str]] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    total_seconds: float = 0.0
    stopped_early: bool = False

    def count(self, *outcomes: str) -> int:
        return sum(1 for c in self.checks if c.outcome in outcomes)


# ---------------------------------------------------------------- privacy (pure)

_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_IPV4 = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
# IPv6 with "::", or with at least five groups (so times like 16:28:07 are left alone).
_IPV6 = re.compile(r"(?<![\w:])(?:(?:[0-9A-Fa-f]{1,4}:){1,7}:(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4})*)?"
                   r"|::(?:[0-9A-Fa-f]{1,4}:){0,6}[0-9A-Fa-f]{1,4}"
                   r"|(?:[0-9A-Fa-f]{1,4}:){4,7}[0-9A-Fa-f]{1,4})(?![\w:])")


_UUID = re.compile(r"\b[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\b")
_HEX_ID = re.compile(r"\b[0-9a-fA-F]{32}\b")  # machine id, boot id
_WWN = re.compile(r"\b(?:0x|eui\.|naa\.|nvme\.)[0-9a-fA-F]{12,}\b")  # a drive's world-wide name
_SERIAL = re.compile(r"(?i)(\bserial(?:[ _]?number)?\b[\"']?\s*[:=]\s*[\"']?)([^\s\"',}|]+)")
_REMOVABLE = re.compile(r"/run/media/[^/\s\"']+/[^\s\"',|]+")


def redact(text: str, secrets: dict[str, str]) -> str:
    """Replace each personal value with its label, then hide hardware, network and disk
    identifiers. Values are matched as whole words, so a user called "lee" does not change
    "Sleep". Loopback (127.x, ::1) is kept: it is the same on every computer."""
    for value, label in sorted(secrets.items(), key=lambda kv: -len(kv[0])):
        if value and len(value) >= 2:
            text = re.sub(rf"(?<![\w-]){re.escape(value)}(?![\w-])", label, text, flags=re.IGNORECASE)
    text = _REMOVABLE.sub("/run/media/[user]/[drive]", text)
    text = _SERIAL.sub(lambda m: m.group(1) + "[serial]", text)
    text = _UUID.sub("[id]", text)
    text = _HEX_ID.sub("[id]", text)
    text = _WWN.sub("[id]", text)
    text = _MAC.sub("[hardware address]", text)
    text = _IPV4.sub(lambda m: m.group(0) if m.group(0).startswith("127.") else "[IP address]", text)
    text = _IPV6.sub(lambda m: m.group(0) if m.group(0) == "::1" else "[IP address]", text)
    return text


# ---------------------------------------------------------------- rendering (pure)

def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def _time(seconds: float) -> str:
    return f"{seconds:.1f} s" if seconds < 60 else f"{seconds / 60:.1f} min"


def render(report: Report, secrets: dict[str, str] | None = None) -> str:
    problems = report.count(*PROBLEMS)
    lines = ["# Linux Command Center: self-test report", ""]
    if report.stopped_early:
        verdict = "**Stopped before the end.** The results below are only for the checks that ran."
    elif problems:
        verdict = f"**{problems} problem(s) found.** See “Problems, and why” below."
    else:
        verdict = "**Everything that could be checked on this computer works.**"
    lines += [verdict, "",
              f"- Checks: {len(report.checks)} · works {report.count(WORKS)} · with a warning "
              f"{report.count(WARN)} · failed {report.count(FAILED)} · unclear {report.count(UNKNOWN)} · "
              f"not on this computer {report.count(NOT_HERE)} · not checked {report.count(SKIPPED)}",
              f"- Started {report.started}, took {_time(report.total_seconds)}",
              "- Read-only: the self-test changed nothing on this computer (only the app's own activity log "
              "notes what it ran).", ""]
    if report.facts:
        lines += ["## This computer", ""] + [f"- **{k}:** {v}" for k, v in report.facts] + [""]
    section = None
    for c in report.checks:
        if c.section != section:
            if section is not None:
                lines.append("")
            section = c.section
            lines += [f"## {section}", "", "| Check | Result | Time | Why |", "|---|---|---|---|"]
        lines.append(f"| {_cell(c.name)} | {MARK[c.outcome]} | {_time(c.seconds)} | {_cell(c.why)} |")
    if section is not None:
        lines.append("")
    issues = [c for c in report.checks if c.outcome in PROBLEMS]
    if issues:
        lines += ["## Problems, and why", ""]
        for c in issues:
            lines += [f"### {c.name} ({c.section})", "", c.why, ""]
            if c.detail.strip():
                detail = c.detail.strip().splitlines()
                more = len(detail) - DETAIL_LINES
                lines += ["```"] + detail[:DETAIL_LINES] + ([f"… {more} more line(s)"] if more > 0 else []) + ["```", ""]
    slow = sorted((c for c in report.checks if c.seconds >= 0.05), key=lambda c: -c.seconds)[:5]
    if slow:
        lines += ["## Slowest checks", ""] + [f"- {c.name}: {_time(c.seconds)}" for c in slow] + [""]
    lines += ["## What the self-test does not check", "",
              "- Making changes (installing, updating, rolling back, starting or stopping services). It only "
              "makes their read-only previews.",
              "- Whether the system's permission window (Polkit) appears, and in Gaming Mode.",
              "- Destructive operations: none exist. Only their safeguards are checked.", ""]
    text = "\n".join(lines)
    return redact(text, secrets or {})
