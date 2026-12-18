"""Shared data model: risk levels, effects, statuses and structured results.

Everything the UI shows about an operation's outcome is expressed with these
types, so the UI never has to interpret raw command output.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Any, Union


class RiskLevel(IntEnum):
    """Five-level safety classification. Enforced by OperationService."""

    READ_ONLY = 0
    LOW = 1
    MODERATE = 2
    HIGH = 3
    DESTRUCTIVE = 4

    @property
    def label(self) -> str:
        return {
            0: "Read-only",
            1: "Low risk",
            2: "Moderate risk",
            3: "High risk",
            4: "Destructive",
        }[int(self)]


class Effect(Enum):
    """What an operation touches. Declared per operation, shown to the user."""

    READS_HARDWARE = "Reads hardware information"
    READS_SYSTEM_STATE = "Reads system state"
    READS_LOGS = "Reads system logs"
    READS_PROCESSES = "Reads the list of running programs"
    READS_NETWORK_STATE = "Reads network settings"
    READS_SOFTWARE = "Reads installed software"
    CONTACTS_INTERNET = "Contacts the internet"
    # Phase 3: operations that change the computer.
    CHANGES_APPS = "Installs, updates or removes apps"
    CHANGES_SYSTEM = "Changes the operating system (takes effect after a restart)"
    DELETES_CACHE = "Deletes cached files that are downloaded again when needed"
    CHANGES_SERVICES = "Starts, stops or changes a background service of the system"
    ERASES_DATA = "Permanently erases or overwrites data"
    # Phase 6: package-based systems update in place, not after a restart.
    CHANGES_PACKAGES = "Replaces the system's packages with newer versions, in place"


class Status(Enum):
    OK = "ok"
    WARNING = "warning"
    FAILED = "failed"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"

    @property
    def label(self) -> str:
        return {
            "ok": "OK",
            "warning": "Warning",
            "failed": "Failed",
            "unsupported": "Not supported on this computer",
            "unknown": "Unknown",
        }[self.value]


# Worse statuses sort higher, so a result's overall status can be the maximum.
_SEVERITY = {
    Status.OK: 0,
    Status.UNKNOWN: 1,
    Status.UNSUPPORTED: 1,
    Status.WARNING: 2,
    Status.FAILED: 3,
}


def worst(*statuses: Status) -> Status:
    """Return the most severe status, or OK when given none."""
    if not statuses:
        return Status.OK
    return max(statuses, key=lambda s: _SEVERITY[s])


@dataclass(frozen=True)
class Table:
    title: str
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    # Optional per-row status, same length as rows, used to colour rows.
    row_status: tuple[Status, ...] = ()

    def __post_init__(self) -> None:
        for row in self.rows:
            if len(row) != len(self.columns):
                raise ValueError(f"row {row!r} does not match columns {self.columns!r}")
        if self.row_status and len(self.row_status) != len(self.rows):
            raise ValueError("row_status must match rows")


@dataclass(frozen=True)
class KeyValue:
    title: str
    pairs: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Gauge:
    title: str
    label: str
    fraction: float  # 0.0 .. 1.0
    status: Status = Status.OK


Section = Union[Table, KeyValue, Gauge]


@dataclass(frozen=True)
class Result:
    status: Status
    summary: str
    sections: tuple[Section, ...] = ()
    # What actually ran, for the "Technical details" view.
    technical: str = ""
    raw_output: str = ""


@dataclass(frozen=True)
class Receipt:
    """What the service recorded about one run (also written to the audit log)."""

    operation_id: str
    params: dict[str, Any]
    risk: RiskLevel
    started: float
    finished: float
    status: Status
    summary: str
    refused: bool = False
    extra: dict[str, Any] = field(default_factory=dict)
