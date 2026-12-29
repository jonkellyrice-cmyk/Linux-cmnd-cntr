"""The one way this app updates itself ("Update Linux Command Center").

Only for a copy installed by packaging/install.sh (root-owned, in /usr/local). Reading what is
new uses GitHub's public API for one fixed repository and branch. Installing runs exactly one
command, through Polkit's pkexec, which asks for an administrator password every time:

    pkexec /usr/local/lib/linux-command-center/update-helper <40-character commit>

The helper (root-owned, installed by install.sh) downloads the fixed repository's main branch
itself, refuses unless its newest commit is exactly the one given (the one the user previewed),
and runs that commit's installer. Nothing from the user's account is used as code: no checkout,
no path, no option. This module is the only user of pkexec (tests/security checks that).
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from lcc.backends.exec import UPDATE_HELPER, ExecResult, Executor, is_trusted_executable

REPOSITORY = "jonkellyrice-cmyk/Linux-cmnd-cntr"
BRANCH = "main"
APP_DIR = "/usr/local/lib/linux-command-center"
HELPER = UPDATE_HELPER  # the runner refuses pkexec with anything else (lcc.backends.exec)
SOURCE_FILE = f"{APP_DIR}/source-commit"
API = f"https://api.github.com/repos/{REPOSITORY}"
COMMIT = re.compile(r"^[0-9a-f]{40}$")
MAX_BYTES = 2 * 1024 * 1024
TIMEOUT_S = 20
INSTALL_TIMEOUT_S = 900
MAX_CHANGES = 25
SAME_ANSWER_S = 30  # a preview and its fingerprint, taken moments apart, use one answer from GitHub
PKEXEC = "pkexec"  # the only place in the app that names it (tests/security checks that)


class UpdateUnavailable(Exception):
    """GitHub could not be asked, or answered something unexpected."""


@dataclass(frozen=True)
class Version:
    commit: str
    date: str
    title: str

    @property
    def short(self) -> str:
        return self.commit[:7]


def fetch_json(url: str) -> object:
    """GET one of the fixed API addresses (HTTPS, certificate checked by Python's defaults)."""
    if not url.startswith(API + "/"):
        raise UpdateUnavailable("not an address this app asks")
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                                   "User-Agent": "linux-command-center"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310 - fixed https URL
            body = response.read(MAX_BYTES + 1)
    except OSError as exc:  # includes URLError, HTTPError and timeouts
        raise UpdateUnavailable(f"GitHub could not be reached ({exc})") from exc
    if len(body) > MAX_BYTES:
        raise UpdateUnavailable("GitHub's answer was too large")
    try:
        return json.loads(body)
    except ValueError as exc:
        raise UpdateUnavailable("GitHub's answer could not be read") from exc


def parse_version(data: object) -> Version:
    """A commit from GitHub's API: its ID, date and first line of its message."""
    if not isinstance(data, dict) or not COMMIT.match(str(data.get("sha", ""))):
        raise UpdateUnavailable("GitHub's answer had no commit")
    commit = data.get("commit") or {}
    message = str((commit.get("message") or "")).strip().splitlines()
    date = str(((commit.get("committer") or {}).get("date")) or "")[:10]
    return Version(str(data["sha"]), date, message[0][:200] if message else "")


def parse_changes(data: object) -> tuple[str, list[Version]]:
    """GitHub's compare answer: how the newest version relates to the installed one ("ahead":
    it is newer; "behind": older; "identical"; "diverged") and the new commits, oldest first."""
    commits = data.get("commits") if isinstance(data, dict) else None
    status = data.get("status") if isinstance(data, dict) else None
    if not isinstance(commits, list) or status not in ("ahead", "behind", "identical", "diverged"):
        raise UpdateUnavailable("GitHub's answer had no list of changes")
    return status, [parse_version(c) for c in commits[-MAX_CHANGES:]]


@dataclass
class AppUpdater:
    executor: Executor | None = None
    fetch: Callable[[str], object] = fetch_json
    helper: str = HELPER
    source_file: str = SOURCE_FILE
    trusted: Callable[[str], bool] = is_trusted_executable
    clock: Callable[[], float] = time.monotonic
    _cached: tuple[float, Version] | None = field(default=None, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def installed_here(self) -> bool:
        """True for a copy installed by install.sh: its root-owned helper is in place."""
        return self.trusted(self.helper)

    def installed_commit(self) -> str | None:
        try:
            with open(self.source_file, encoding="ascii") as f:
                text = f.read(100).strip()
        except (OSError, ValueError):
            return None
        return text if COMMIT.match(text) else None

    def latest(self) -> Version:
        """The newest commit on the branch. An answer less than SAME_ANSWER_S old is reused, so a
        preview and the fingerprint taken just after it agree. (A stale answer is safe: the run
        installs the confirmed commit, and the helper refuses it if main has moved on.)"""
        with self._lock:
            if self._cached and self.clock() - self._cached[0] < SAME_ANSWER_S:
                return self._cached[1]
        version = parse_version(self.fetch(f"{API}/commits/{BRANCH}"))
        with self._lock:
            self._cached = (self.clock(), version)
        return version

    def changes(self, installed: str, latest: str) -> tuple[str, list[Version]]:
        return parse_changes(self.fetch(f"{API}/compare/{installed}...{latest}"))

    def install(self, commit: str) -> ExecResult:
        if not COMMIT.match(commit):
            raise ValueError("not a full commit ID")
        executor = self.executor or Executor()
        return executor.run(PKEXEC, (HELPER, commit), timeout=INSTALL_TIMEOUT_S)
