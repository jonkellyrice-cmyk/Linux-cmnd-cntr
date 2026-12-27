"""Phase 7: `python3 -m lcc --self-test` prints the same report as the Self-Test button, with no
window, and saves it. Exit code 0 when no problem was found, 1 otherwise, 2 if the self-test itself
crashed, 130 if stopped with Ctrl+C (it stops after the current check; a stopped run is not
saved). Read-only."""
from __future__ import annotations

import signal
import sys
import time

from lcc.core.audit import AuditLog
from lcc.core.model import RiskLevel
from lcc.core.service import OperationService
from lcc.operations import build_registry
from lcc.platform.detect import Context
from lcc.selftest import runner
from lcc.selftest.report import PROBLEMS


def gamepad_probe():
    try:
        from lcc.input.sdl import SDLGamepad
        pad = SDLGamepad()
    except Exception as exc:  # noqa: BLE001
        return False, 0, str(exc) or type(exc).__name__
    try:
        # Controllers already plugged in are announced a moment after start-up.
        count = 0
        for _ in range(5):
            count = max(count, len(pad.sample()))
            time.sleep(0.1)
        return True, count, ""
    finally:
        pad.close()


CRASHED = 2


def main(out=None) -> int:
    try:
        return _main(out or sys.stdout)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001 - a crash must be told apart from "problems found"
        print(f"The self-test crashed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return CRASHED


def _main(out) -> int:
    context = Context.default()
    registry = build_registry()
    service = OperationService(registry, context, AuditLog(), max_risk=RiskLevel.READ_ONLY)
    stop = []

    def on_interrupt(_sig, _frame):
        stop.append(True)
        signal.signal(signal.SIGINT, signal.default_int_handler)
        print("Stopping after the current check (Ctrl+C again to quit at once)…", file=sys.stderr, flush=True)
    previous = signal.signal(signal.SIGINT, on_interrupt)
    try:
        def progress(i, n, name):
            if name:
                print(f"[{i + 1}/{n}] {name}", file=sys.stderr, flush=True)
        report, text = runner.run_all(registry, service, context, gamepad_probe, progress, lambda: bool(stop))
    finally:
        signal.signal(signal.SIGINT, previous)
        service.shutdown()
    print(text, file=out)
    if report.stopped_early:
        print("\nNot saved, because the self-test was stopped before the end.", file=sys.stderr)
        return 130
    try:
        print(f"\nSaved to {runner.save(text)}", file=sys.stderr)
    except OSError as exc:
        print(f"\nCould not save the report: {exc}", file=sys.stderr)
    return 1 if report.count(*PROBLEMS) else 0
