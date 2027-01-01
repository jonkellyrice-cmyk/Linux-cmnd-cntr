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
}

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
        path = resolve(name, self.allowed)
        argv = [path, *check_args(args)]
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
            except ProcessLookupError:
                pass
            proc.wait()
        for t in readers:
            t.join(timeout=2)
        return ExecResult(
            argv=tuple(argv),
            returncode=proc.returncode,
            stdout=b"".join(out_chunks).decode("utf-8", "replace"),
            stderr=b"".join(err_chunks).decode("utf-8", "replace"),
            timed_out=timed_out,
            truncated=truncated[0],
        )


# ---------------------------------------------------------------- Terminal Commands
# The one place a visible terminal window is opened, for lcc.core.terminal_commands only (tests
# check that): it shows the command, runs it as the person in bash, and stays open until they
# press Enter. The terminal and bash must pass the same checks as any allowlisted program.

TERMINALS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # name: (candidate paths, arguments that come before the command)
    "konsole": (("/usr/bin/konsole",), ("-e",)),
    "ptyxis": (("/usr/bin/ptyxis",), ("--new-window", "--")),
}
TERMINAL_SHELL = ("/usr/bin/bash", "/bin/bash")
_TERMINAL_ENV = ("DISPLAY", "WAYLAND_DISPLAY", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP",
                 "XDG_CONFIG_DIRS", "XDG_CONFIG_HOME", "KDE_FULL_SESSION", "KDE_SESSION_VERSION", "USER", "LOGNAME")


class NoTerminal(Exception):
    """No trusted terminal app is installed: the command can still be copied."""


def find_terminal() -> tuple[str, str, tuple[str, ...]] | None:
    """(name, path, arguments) of the first trusted terminal app, or None."""
    for name, (paths, before) in TERMINALS.items():
        for path in paths:
            if is_trusted_executable(path):
                return name, path, before
    return None


def terminal_script(command: str) -> str:
    """What bash runs in the window: show the command, run it, say how it ended, wait for Enter."""
    import shlex
    return (f"printf 'Running: %s\\n\\n' {shlex.quote(command)}\n"
            f"{command}\n"
            "status=$?\necho\n"
            "if [ \"$status\" -eq 0 ]; then echo 'Finished.'; "
            "else echo \"It stopped with an error (exit code $status).\"; fi\n"
            "read -r -p 'Press Enter to close this window. ' _\n")


def terminal_argv(command: str, terminal: tuple[str, str, tuple[str, ...]] | None = None,
                  shell: str | None = None) -> list[str]:
    found = terminal or find_terminal()
    if found is None:
        raise NoTerminal("no terminal app (Konsole or Ptyxis) is installed")
    bash = shell or next((p for p in TERMINAL_SHELL if is_trusted_executable(p)), None)
    if bash is None:
        raise NoTerminal("bash is not installed")
    _name, path, before = found
    return [path, *before, bash, "-c", terminal_script(check_args([command])[0])]


def terminal_env(parent: dict[str, str] | None = None) -> dict[str, str]:
    parent = os.environ if parent is None else parent
    env = build_env(parent)
    env.update({k: parent[k] for k in _TERMINAL_ENV if k in parent})
    env["PATH"] = "/usr/local/bin:" + _FIXED_ENV["PATH"]  # the app's own command is in /usr/local/bin
    return env


def open_terminal(command: str) -> str:
    """Open a terminal window running `command` (see terminal_script). Returns the terminal's name."""
    found = find_terminal()
    argv = terminal_argv(command, found)
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=terminal_env(), shell=False, close_fds=True, start_new_session=True)
    threading.Thread(target=proc.wait, daemon=True).start()  # collect it when the window closes
    return found[0] if found else "terminal"


# ---------------------------------------------------------------- My Apps
# The one place a home-made app is started, for lcc.core.my_apps only (tests check that): the fixed
# argv "flatpak run <app id>", where the id must be one of the project's own ("local.lcc.<Name>").
# It runs as the person, in the Flatpak sandbox, detached, with the desktop session's variables.

HOME_APP_ID = re.compile(r"local\.lcc\.[A-Z][A-Za-z0-9]{0,63}")


def home_app_argv(app_id: str) -> list[str]:
    if not isinstance(app_id, str) or not HOME_APP_ID.fullmatch(app_id):
        raise ExecRefused(f"not one of this project's apps: {app_id!r}")
    return [resolve("flatpak"), "run", app_id]


def launch_home_app(app_id: str) -> None:
    """Start the home-made app `app_id` and return at once (it keeps running after this app closes)."""
    argv = home_app_argv(app_id)
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env=terminal_env(), shell=False, close_fds=True, start_new_session=True)
    threading.Thread(target=proc.wait, daemon=True).start()
