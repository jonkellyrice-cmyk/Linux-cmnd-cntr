"""Allowlisted program runner.

Rules (each one is tested):
- Only programs named in ALLOWED_PROGRAMS can run, from fixed absolute paths.
- The resolved file must be a regular file owned by root and not writable by
  group or others, so a user-writable file can never stand in for it.
- Arguments are a list of strings, passed straight to execve: no shell, so
  nothing in an argument is ever interpreted as a command.
- The environment is rebuilt from scratch (fixed PATH, C locale, a few
  harmless variables); nothing like LD_PRELOAD can leak in.
- Every run has a time limit and an output-size cap.
"""
from __future__ import annotations

import os
import re
import signal
import stat
import subprocess
import threading
from dataclasses import dataclass
from typing import Iterable, Sequence

# name -> candidate absolute paths, first trusted one wins.
ALLOWED_PROGRAMS: dict[str, tuple[str, ...]] = {
    "lsblk": ("/usr/bin/lsblk", "/bin/lsblk"),
    "lscpu": ("/usr/bin/lscpu", "/bin/lscpu"),
    "ip": ("/usr/sbin/ip", "/usr/bin/ip", "/sbin/ip"),
    "journalctl": ("/usr/bin/journalctl", "/bin/journalctl"),
    "rpm-ostree": ("/usr/bin/rpm-ostree",),
    "flatpak": ("/usr/bin/flatpak",),
    "nvidia-smi": ("/usr/bin/nvidia-smi",),
    # Phase 6: PackageKit's client, for package-based systems (Fedora, Ubuntu, Debian).
    "pkcon": ("/usr/bin/pkcon",),
    # Polkit's way to run one program as root after asking for a password. Used only by
    # lcc.backends.app_update, always with its fixed helper (tests/security checks that).
    "pkexec": ("/usr/bin/pkexec",),
}

# The only thing pkexec may ever run: the app's updater, with one full commit ID. Checked here,
# in the runner itself, so no other code holding an Executor can use pkexec for anything else.
UPDATE_HELPER = "/usr/local/lib/linux-command-center/update-helper"
_COMMIT = re.compile(r"[0-9a-f]{40}")


def _pkexec_args_ok(args: list[str]) -> bool:
    return len(args) == 2 and args[0] == UPDATE_HELPER and _COMMIT.fullmatch(args[1]) is not None


ARGUMENT_RULES = {"pkexec": _pkexec_args_ok}

# Variables copied from the parent environment if present. Nothing else is.
_PASSTHROUGH_ENV = ("HOME", "XDG_RUNTIME_DIR", "XDG_DATA_HOME", "XDG_DATA_DIRS",
                    "DBUS_SESSION_BUS_ADDRESS")
_FIXED_ENV = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}

DEFAULT_MAX_OUTPUT = 4 * 1024 * 1024  # bytes per stream


class ExecRefused(Exception):
    pass


class ProgramUnavailable(Exception):
    """The program is allowed but not installed (or not trustworthy) here."""


@dataclass(frozen=True)
class ExecResult:
    argv: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False
    truncated: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    def describe(self) -> str:
        return " ".join(self.argv)


def is_trusted_executable(path: str) -> bool:
    try:
        st = os.stat(path)  # follows symlinks: we check the real target
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    if st.st_uid != 0:
        return False
    if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return False
    # Every folder above the real file must be root's too, or someone could swap the file.
    folder = os.path.dirname(os.path.realpath(path))
    while True:
        try:
            d = os.stat(folder)
        except OSError:
            return False
        if d.st_uid != 0 or d.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return False
        parent = os.path.dirname(folder)
        if parent == folder:
            break
        folder = parent
    return os.access(path, os.X_OK)


def resolve(name: str, allowed: dict[str, tuple[str, ...]] | None = None) -> str:
    table = ALLOWED_PROGRAMS if allowed is None else allowed
    if name not in table:
        raise ExecRefused(f"program {name!r} is not on the allowlist")
    for candidate in table[name]:
        if not os.path.isabs(candidate):
            raise ExecRefused(f"allowlist entry for {name!r} is not absolute")
        if is_trusted_executable(candidate):
            return candidate
    raise ProgramUnavailable(f"{name} is not installed on this computer")


def build_env(parent: dict[str, str] | None = None) -> dict[str, str]:
    parent = os.environ if parent is None else parent
    env = {k: parent[k] for k in _PASSTHROUGH_ENV if k in parent}
    env.update(_FIXED_ENV)
    return env


def check_args(args: Iterable[object]) -> list[str]:
    out = []
    for a in args:
        if not isinstance(a, str):
            raise ExecRefused("arguments must be strings")
        if "\x00" in a:
            raise ExecRefused("arguments may not contain NUL")
        out.append(a)
    return out


def _bounded_read(stream, limit: int, sink: list, flag: list) -> None:
    total = 0
    while True:
        chunk = stream.read(65536)
        if not chunk:
            break
        if total < limit:
            keep = chunk[: limit - total]
            sink.append(keep)
            if len(keep) < len(chunk):
                flag[0] = True
        else:
            flag[0] = True  # keep draining so the child never blocks
        total += len(chunk)


class Executor:
    def __init__(self, allowed: dict[str, tuple[str, ...]] | None = None,
                 max_output: int = DEFAULT_MAX_OUTPUT) -> None:
        self.allowed = ALLOWED_PROGRAMS if allowed is None else allowed
        self.max_output = max_output

    def available(self, name: str) -> bool:
        try:
            resolve(name, self.allowed)
            return True
        except (ExecRefused, ProgramUnavailable):
            return False

    def run(self, name: str, args: Sequence[str] = (), timeout: float = 15) -> ExecResult:
        checked = check_args(args)
        rule = ARGUMENT_RULES.get(name)
        if rule is not None and not rule(checked):
            raise ExecRefused(f"{name} may not run with these arguments")
        path = resolve(name, self.allowed)
        argv = [path, *checked]
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=build_env(),
            shell=False,
            close_fds=True,
            start_new_session=True,  # own process group, so a timeout kills children too
        )
        out_chunks: list[bytes] = []
        err_chunks: list[bytes] = []
        truncated = [False]
        readers = [
            threading.Thread(target=_bounded_read, args=(proc.stdout, self.max_output, out_chunks, truncated), daemon=True),
            threading.Thread(target=_bounded_read, args=(proc.stderr, self.max_output, err_chunks, truncated), daemon=True),
        ]
        for t in readers:
            t.start()
        timed_out = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                # Gone already, or it runs as another user (pkexec): it cannot be stopped from here.
                pass
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:  # still running as root: leave it, and say it timed out
                pass
        for t in readers:
            t.join(timeout=2)
        return ExecResult(
            argv=tuple(argv),
            returncode=proc.returncode if proc.returncode is not None else -9,
            stdout=b"".join(out_chunks).decode("utf-8", "replace"),
            stderr=b"".join(err_chunks).decode("utf-8", "replace"),
            timed_out=timed_out,
            truncated=truncated[0],
        )
