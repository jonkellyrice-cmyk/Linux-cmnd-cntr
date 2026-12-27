"""Processes: running programs and what uses the most resources. Read-only."""
from __future__ import annotations

import time

from lcc.core.model import Effect, Result, RiskLevel, Status, Table
from lcc.core.registry import Category, Operation, Registry
from lcc.operations._common import human_bytes

_STATES = {"running": "Running", "sleeping": "Idle", "disk-sleep": "Waiting for disk",
           "stopped": "Paused", "zombie": "Ended (not cleaned up)", "idle": "Idle",
           "tracing-stop": "Paused (debugger)", "dead": "Ended"}


def sample_processes(interval: float = 0.5) -> list[dict]:
    """Two CPU samples `interval` apart so percentages are meaningful."""
    import psutil

    procs = list(psutil.process_iter(["pid", "name", "username", "status", "memory_info", "exe"]))
    for p in procs:
        try:
            p.cpu_percent(None)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    time.sleep(interval)
    out = []
    ncpu = psutil.cpu_count() or 1
    for p in procs:
        try:
            cpu = p.cpu_percent(None) / ncpu  # share of the whole machine, like Task Manager
            info = p.info
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        mem = info.get("memory_info")
        out.append({
            "pid": info.get("pid"), "name": info.get("name") or "?", "user": info.get("username") or "?",
            "status": info.get("status") or "?", "cpu": cpu, "rss": mem.rss if mem else 0,
        })
    return out


def _row(p: dict) -> tuple[str, ...]:
    return (p["name"], str(p["pid"]), p["user"], f"{p['cpu']:.1f}%", human_bytes(p["rss"], True),
            _STATES.get(p["status"], p["status"]))


_COLUMNS = ("Program", "Process ID", "User", "CPU", "Memory", "State")


def build_list(procs: list[dict]) -> Result:
    procs = sorted(procs, key=lambda p: (p["name"].lower(), p["pid"]))
    zombies = sum(1 for p in procs if p["status"] == "zombie")
    rows = tuple(_row(p) for p in procs)
    statuses = tuple(Status.WARNING if p["status"] == "zombie" else Status.OK for p in procs)
    summary = f"{len(procs)} programs and background tasks are running."
    if zombies:
        summary += f" {zombies} ended task(s) have not been cleaned up by their parent program."
    return Result(Status.OK, summary, (Table("Running programs", _COLUMNS, rows, statuses),))


def build_top(procs: list[dict], n: int = 15) -> Result:
    by_cpu = sorted(procs, key=lambda p: p["cpu"], reverse=True)[:n]
    by_mem = sorted(procs, key=lambda p: p["rss"], reverse=True)[:n]
    total_cpu = sum(p["cpu"] for p in procs)
    st = Status.WARNING if total_cpu >= 90 else Status.OK
    top = by_cpu[0] if by_cpu else None
    if top and top["cpu"] >= 1:
        summary = f"Busiest right now: {top['name']} ({top['cpu']:.0f}% of the processor)."
    else:
        summary = "The computer is mostly idle."
    return Result(st, summary, (Table("Using the most processor", _COLUMNS, tuple(_row(p) for p in by_cpu)),
                                Table("Using the most memory", _COLUMNS, tuple(_row(p) for p in by_mem))))


def run_list(_params, _ctx) -> Result:
    r = build_list(sample_processes())
    return Result(r.status, r.summary, r.sections, technical="psutil: /proc/<pid>/stat, status")


def run_top(_params, _ctx) -> Result:
    r = build_top(sample_processes(1.0))
    return Result(r.status, r.summary, r.sections, technical="psutil: two CPU samples 1 s apart")


def register(reg: Registry) -> None:
    reg.register(Operation(
        id="process.list", title="Show Running Programs", category=Category.PROCESSES,
        summary="Lists every program and background task that is running, with its processor and memory use.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_PROCESSES,), run=run_list,
        technical="/proc via psutil", keywords=("process", "task manager", "ps", "running", "apps")))
    reg.register(Operation(
        id="process.top", title="What's Using My Computer?", category=Category.PROCESSES,
        summary="Shows the programs using the most processor time and the most memory right now.",
        risk=RiskLevel.READ_ONLY, effects=(Effect.READS_PROCESSES,), run=run_top,
        technical="/proc via psutil", keywords=("slow", "top", "htop", "cpu", "memory", "lag", "busy")))
