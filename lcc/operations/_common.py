"""Helpers shared by operation modules: formatting and failure handling."""
from __future__ import annotations

from typing import Callable, Sequence

from lcc.backends.dbus import DBusUnavailable
from lcc.backends.exec import ExecRefused, ExecResult, ProgramUnavailable
from lcc.core.model import Result, Status


def human_bytes(n: float | int | None, binary: bool = False) -> str:
    """1500000000 -> '1.5 GB' (decimal, as printed on drives) or GiB when binary."""
    if n is None:
        return "—"
    step = 1024.0 if binary else 1000.0
    units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"] if binary else ["B", "KB", "MB", "GB", "TB", "PB"]
    value = float(n)
    for unit in units:
        if abs(value) < step or unit == units[-1]:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= step
    return f"{value:.1f} {units[-1]}"  # pragma: no cover


def human_duration(seconds: float | int) -> str:
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes or not parts:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return ", ".join(parts)


def percent(fraction: float) -> str:
    return f"{fraction * 100:.0f}%"


def run_program(ctx, name: str, args: Sequence[str], parse: Callable[[ExecResult], Result],
                timeout: float = 15, nonzero_ok: bool = False, changes: bool = False) -> Result:
    """Run an allowlisted program and parse its output; failures become honest results.

    changes=True for a program that changes the system: if it is stopped for taking too long,
    the change may still finish (rpm-ostreed and Flatpak's system helper carry on without it),
    so the result is "unknown", never "failed"."""
    try:
        res = ctx.executor.run(name, args, timeout=timeout)
    except ProgramUnavailable as exc:
        msg = str(exc)
        return Result(Status.UNSUPPORTED, msg[:1].upper() + msg[1:] + ".", technical=f"{name} {' '.join(args)}")
    except ExecRefused as exc:  # a bug in trusted code, never user input
        return Result(Status.FAILED, "This operation is misconfigured.", technical=str(exc))
    technical = res.describe()
    if res.timed_out and changes:
        return Result(Status.UNKNOWN, f"{name} did not finish within {timeout:.0f} seconds. The change may "
                      "still be happening in the background. Check before trying again.",
                      technical=technical, raw_output=res.stdout)
    if res.timed_out:
        return Result(Status.FAILED, f"{name} did not answer within {timeout:.0f} seconds.",
                      technical=technical, raw_output=res.stdout)
    if not res.ok and not nonzero_ok:
        return Result(Status.FAILED, f"{name} reported an error.", technical=technical,
                      raw_output=(res.stderr or res.stdout).strip())
    try:
        result = parse(res)
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        return Result(Status.UNKNOWN, "The output could not be understood.",
                      technical=f"{technical}\n{type(exc).__name__}: {exc}", raw_output=res.stdout)
    note = "\n(output was cut short)" if res.truncated else ""
    return Result(result.status, result.summary, result.sections,
                  technical=(result.technical or technical) + note,
                  raw_output=result.raw_output or res.stdout)


def dbus_unavailable(exc: DBusUnavailable, what: str, technical: str) -> Result:
    return Result(Status.UNSUPPORTED, f"{what} is not available on this computer.",
                  technical=f"{technical}\n{exc}")
