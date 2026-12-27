"""Append-only audit log of every operation the service ran or refused.

Stored as JSON lines in the user's state directory. Best effort: a failure
to write the log is reported to the caller but never stops a read-only run.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path

from lcc.core.model import Receipt


def default_audit_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(base) / "linux-command-center" / "audit.jsonl"


class AuditLog:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_audit_path()

    def record(self, receipt: Receipt) -> bool:
        entry = asdict(receipt)
        entry["risk"] = int(receipt.risk)
        entry["status"] = receipt.status.value
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            # O_APPEND so concurrent writers never overwrite each other.
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, default=str, sort_keys=True) + "\n")
            return True
        except OSError:
            return False


class NullAuditLog(AuditLog):
    """For tests."""

    def __init__(self) -> None:
        super().__init__(Path("/dev/null"))
        self.receipts: list[Receipt] = []

    def record(self, receipt: Receipt) -> bool:
        self.receipts.append(receipt)
        return True
