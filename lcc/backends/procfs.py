"""Readers for /proc, /sys and /etc files.

All paths are rooted at a configurable `root` so tests can point them at a
fixture tree. Readers return text or None; they never raise on a missing file.
"""
from __future__ import annotations

import os
from pathlib import Path


class FileSource:
    def __init__(self, root: str = "/") -> None:
        self.root = Path(root)

    def path(self, rel: str) -> Path:
        # Callers pass fixed relative paths from trusted code; normalise anyway
        # and refuse anything that escapes the root.
        p = (self.root / rel.lstrip("/")).resolve()
        root = self.root.resolve()
        if p != root and root not in p.parents:
            raise ValueError(f"path escapes root: {rel!r}")
        return p

    def read(self, rel: str, limit: int = 1024 * 1024) -> str | None:
        try:
            with open(self.path(rel), "r", encoding="utf-8", errors="replace") as fh:
                return fh.read(limit)
        except (OSError, ValueError):
            return None

    def read_strip(self, rel: str) -> str | None:
        text = self.read(rel, 4096)
        return text.strip() if text is not None else None

    def listdir(self, rel: str) -> list[str]:
        try:
            return sorted(os.listdir(self.path(rel)))
        except (OSError, ValueError):
            return []

    def readlink_name(self, rel: str) -> str | None:
        """Basename of a symlink's target (e.g. a device's driver), without following it."""
        parts = Path(rel.lstrip("/")).parts
        if ".." in parts:
            return None
        try:
            return os.path.basename(os.readlink(self.root.joinpath(*parts)))
        except OSError:
            return None
