"""Phase 7: `python3 -m lcc --self-test` prints the same report as the Self-Test button, with no
window, and saves it. Exit code 0 when no problem was found, 1 otherwise. Read-only."""
from __future__ import annotations

import sys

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
        return True, len(pad.sample()), ""
    finally:
        pad.close()


def main(out=None) -> int:
    out = out or sys.stdout
    context = Context.default()
    registry = build_registry()
    service = OperationService(registry, context, AuditLog(), max_risk=RiskLevel.READ_ONLY)
    try:
        def progress(i, n, name):
            if name:
                print(f"[{i + 1}/{n}] {name}", file=sys.stderr, flush=True)
        report, text = runner.run_all(registry, service, context, gamepad_probe, progress)
    finally:
        service.shutdown()
    print(text, file=out)
    try:
        print(f"\nSaved to {runner.save(text)}", file=sys.stderr)
    except OSError as exc:
        print(f"\nCould not save the report: {exc}", file=sys.stderr)
    return 1 if report.count(*PROBLEMS) or report.stopped_early else 0
