"""OperationService: the single entry point for running an operation.

The UI calls `run(op_id, params)`. The service looks the operation up in the
trusted registry, validates parameters, applies the risk policy, runs it with
an overall time limit, turns any failure into a structured result, and records
a receipt. The UI holds no security decisions of its own.
"""
from __future__ import annotations

import concurrent.futures
import time
from typing import Any, Mapping

from lcc.core.audit import AuditLog
from lcc.core.model import Receipt, Result, RiskLevel, Status
from lcc.core.params import ParamError
from lcc.core.registry import Registry, RegistryError

# Phase 1: only read-only operations may run. Raising this is a reviewed change
# in a later phase, never a setting.
MAX_ENABLED_RISK = RiskLevel.READ_ONLY


class OperationRefused(Exception):
    """The service will not run this operation. Message is user-facing."""


class OperationService:
    def __init__(self, registry: Registry, context: Any, audit: AuditLog | None = None,
                 max_risk: RiskLevel = MAX_ENABLED_RISK) -> None:
        if max_risk > MAX_ENABLED_RISK:
            raise ValueError("risk ceiling above what this build allows")
        self.registry = registry
        self.context = context
        self.audit = audit or AuditLog()
        self.max_risk = max_risk
        # One worker per run; a hung runner cannot block the next one.
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="lcc-op")

    def run(self, op_id: str, params: Mapping[str, Any] | None = None) -> tuple[Result, Receipt]:
        started = time.time()
        try:
            op = self.registry.get(op_id)
        except RegistryError as exc:
            raise OperationRefused(str(exc)) from None

        def refuse(reason: str) -> None:
            self.audit.record(Receipt(op.id, dict(params or {}), op.risk, started, time.time(),
                                      Status.FAILED, reason, refused=True))
            raise OperationRefused(reason)

        if op.risk > self.max_risk:
            refuse(f"“{op.title}” is a {op.risk.label.lower()} operation, "
                   "which this version of the app does not allow.")
        try:
            values = op.params.validate(params)
        except ParamError as exc:
            refuse(str(exc))

        future = self._pool.submit(op.run, values, self.context)
        try:
            result = future.result(timeout=op.timeout_s + 2)
            if not isinstance(result, Result):
                result = Result(Status.FAILED, "The operation returned no result.")
        except concurrent.futures.TimeoutError:
            result = Result(Status.FAILED, f"Timed out after {op.timeout_s} seconds.")
        except Exception as exc:  # noqa: BLE001 - every failure becomes a result
            result = Result(Status.FAILED, "The operation failed.",
                            technical=f"{type(exc).__name__}: {exc}")

        receipt = Receipt(op.id, values, op.risk, started, time.time(), result.status, result.summary)
        self.audit.record(receipt)
        return result, receipt

    def options(self, op_id: str) -> tuple[dict[str, list[tuple[str, str]]], str]:
        """The values the UI may offer for an operation's list parameters, and a message if
        they could not be read. Same lookup and risk check as run(); nothing is audited,
        because reading a list changes nothing and runs no operation."""
        try:
            op = self.registry.get(op_id)
        except RegistryError as exc:
            raise OperationRefused(str(exc)) from None
        if op.risk > self.max_risk:
            raise OperationRefused(f"“{op.title}” is not allowed in this version of the app.")
        if op.choices is None:
            return {}, ""
        future = self._pool.submit(op.choices, self.context)
        try:
            raw = future.result(timeout=op.timeout_s + 2)
        except concurrent.futures.TimeoutError:
            return {}, "The list could not be read in time."
        except Exception as exc:  # noqa: BLE001 - a missing service becomes a message
            return {}, str(exc) or type(exc).__name__
        known = {p.name for p in op.params.params}
        out: dict[str, list[tuple[str, str]]] = {}
        for name, items in (raw or {}).items():
            if name in known:
                out[name] = [(str(v), str(label)) for v, label in items]
        return out, ""

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
