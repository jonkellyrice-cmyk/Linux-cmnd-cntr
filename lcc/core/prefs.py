"""User preferences: favourite and recently run operations.

Stored as JSON in the user's config directory. Only operation IDs are kept, and
on load anything that is not a known operation is dropped, so the file can name
operations but never define, change or reclassify one.
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable

MAX_RECENTS = 10
MAX_FAVOURITES = 100


def default_prefs_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "linux-command-center" / "prefs.json"


@dataclass(frozen=True)
class Prefs:
    favourites: tuple[str, ...] = ()
    recents: tuple[str, ...] = ()  # newest first

    def toggle_favourite(self, op_id: str) -> "Prefs":
        if op_id in self.favourites:
            return replace(self, favourites=tuple(f for f in self.favourites if f != op_id))
        return replace(self, favourites=(self.favourites + (op_id,))[-MAX_FAVOURITES:])

    def add_recent(self, op_id: str) -> "Prefs":
        rest = tuple(r for r in self.recents if r != op_id)
        return replace(self, recents=((op_id,) + rest)[:MAX_RECENTS])


MAX_FILE_CHARS = 64 * 1024


def _ids(value, known: set[str], limit: int) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    out: list[str] = []
    for v in value:
        if isinstance(v, str) and v in known and v not in out:
            out.append(v)
    return tuple(out[:limit])


def parse_prefs(text: str | None, known: Iterable[str]) -> Prefs:
    """Never raises: a missing, corrupt or hand-edited file gives empty or filtered prefs."""
    if text and len(text) > MAX_FILE_CHARS:  # a sane file is a few kilobytes
        text = None
    try:
        data = json.loads(text) if text else {}
    except (ValueError, RecursionError):  # RecursionError: deeply nested, hand-made JSON
        data = {}
    if not isinstance(data, dict):
        data = {}
    known = set(known)
    return Prefs(_ids(data.get("favourites"), known, MAX_FAVOURITES), _ids(data.get("recents"), known, MAX_RECENTS))


class PrefsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_prefs_path()

    def load(self, known: Iterable[str]) -> Prefs:
        try:
            text = self.path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = None
        return parse_prefs(text, known)

    def save(self, prefs: Prefs) -> bool:
        """Atomic write (temp file + rename), readable only by the user. Best effort."""
        data = json.dumps({"favourites": list(prefs.favourites), "recents": list(prefs.recents)}, indent=1)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".prefs-", suffix=".json")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(data)
                os.replace(tmp, self.path)
            except BaseException:
                os.unlink(tmp)
                raise
            return True
        except OSError:
            return False


class MemoryPrefsStore(PrefsStore):
    """For tests and when no config directory should be touched."""

    def __init__(self, text: str | None = None) -> None:
        super().__init__(Path("/dev/null"))
        self.text = text
        self.saved: list[Prefs] = []

    def load(self, known: Iterable[str]) -> Prefs:
        return parse_prefs(self.text, known)

    def save(self, prefs: Prefs) -> bool:
        self.saved.append(prefs)
        return True
