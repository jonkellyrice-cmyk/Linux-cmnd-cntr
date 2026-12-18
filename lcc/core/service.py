"""OperationService: the single entry point for running an operation.

Phase 3: operations of moderate risk run only with a confirmation token from
`preview()`: single use, tied to the same parameters, valid for 10 minutes, and
refused if the operation's fingerprint of the system changed since the preview.
Operations that change anything get a receipt section in their result.

The UI calls `run(op_id, params)`. The service looks the operation up in the
trusted registry, validates parameters, applies the risk policy, runs it with
an overall time limit, turns any failure into a structured result, and records
a receipt. The UI holds no security decisions of its own.
"""
from __future__ import annotations

import concurrent.futures
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any, Mapping

from lcc.core.audit import AuditLog
from lcc.core.model import KeyValue, Receipt, Result, RiskLevel, Status
from lcc.core.params import ParamError
from lcc.core.registry import Registry, RegistryError

# The highest risk this build can run. Phase 3 raised it from READ_ONLY to MODERATE
# (low and moderate maintenance: app installs and updates, system update and rollback);
# Phase 4 raised it to HIGH (Advanced Mode: managing system services). DESTRUCTIVE stays
# refused. Raising it again is a reviewed change in a later phase, never a setting.
# Each session has its own ceiling at or below this one, fixed when the service is built;
# it defaults to READ_ONLY, and the app raises it only from its start-up switches.
MAX_ENABLED_RISK = RiskLevel.HIGH
CONFIRM_AT = RiskLevel.MODERATE
CONFIRMATION_TTL_S = 600


@dataclass(frozen=True)
class _Pending:
    op_id: str
    params: dict
    fingerprint: str | None
    created: float


class OperationRefused(Exception):
    """The service will not run this operation. Message is user-facing."""


class OperationService:
    def __init__(self, registry: Registry, context: Any, audit: AuditLog | None = None,
                 max_risk: RiskLevel = RiskLevel.READ_ONLY) -> None:
        if not isinstance(max_risk, RiskLevel) or max_risk > MAX_ENABLED_RISK:
            raise ValueError("risk ceiling above what this build allows")
        self.registry = registry
        self.context = context
        self.audit = audit or AuditLog()
        self._max_risk = max_risk
        self._pending: dict[str, _Pending] = {}
        self._lock = threading.Lock()
        # One worker per run; a hung runner cannot block the next one.
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="lcc-op")

    @property
    def max_risk(self) -> RiskLevel:
        """The session's ceiling, set at start-up (Phase 4). A read-only property, so the app's own
        code cannot change it by mistake. It is not a barrier against code running inside the app."""
        return self._max_risk

    def _call(self, fn, values, timeout: float):
        return self._pool.submit(fn, values, self.context).result(timeout=timeout)

    def preview(self, op_id: str, params: Mapping[str, Any] | None = None) -> tuple[Result, str]:
        """What an operation would do, and a confirmation token to pass to run(). Read-only.

        The token is "" when the preview could not be made; such an operation cannot run."""
        try:
            op = self.registry.get(op_id)
        except RegistryError as exc:
            raise OperationRefused(str(exc)) from None
        if op.risk > self.max_risk:
            raise OperationRefused(f"“{op.title}” is not allowed in this session.")
        if op.preview is None:
            raise OperationRefused(f"“{op.title}” has no preview.")
        try:
            values = op.params.validate(params)
        except ParamError as exc:
            raise OperationRefused(str(exc)) from None
        try:
            result = self._call(op.preview, values, op.timeout_s + 2 if op.timeout_s < 60 else 62)
            fingerprint = self._call(op.fingerprint, values, 62) if op.fingerprint else None
        except concurrent.futures.TimeoutError:
            return Result(Status.FAILED, "The preview could not be made in time."), ""
        except Exception as exc:  # noqa: BLE001
            return Result(Status.FAILED, "The preview could not be made.",
                          technical=f"{type(exc).__name__}: {exc}"), ""
        if not isinstance(result, Result) or result.status in (Status.FAILED, Status.UNSUPPORTED):
            return (result if isinstance(result, Result) else Result(Status.FAILED, "No preview.")), ""
        token = secrets.token_urlsafe(16)
        with self._lock:
            now = time.time()
            self._pending = {k: p for k, p in self._pending.items() if now - p.created < CONFIRMATION_TTL_S}
            self._pending[token] = _Pending(op.id, values, fingerprint, now)
        return result, token

    def _receipt_section(self, op, started: float, result: Result) -> KeyValue:
        fmt = "%Y-%m-%d %H:%M:%S"
        return KeyValue("Receipt", (
            ("Operation", op.title),
            ("Started", time.strftime(fmt, time.localtime(started))),
            ("Finished", time.strftime(fmt)),
            ("Outcome", result.status.label),
            ("Undo", op.undo_hint or op.reversible.value),
        ))

    def run(self, op_id: str, params: Mapping[str, Any] | None = None,
            confirmation: str | None = None) -> tuple[Result, Receipt]:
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

        if op.risk >= CONFIRM_AT:
            with self._lock:
                pending = self._pending.pop(confirmation, None) if confirmation else None
            if pending is None:
                refuse(f"“{op.title}” needs to be previewed and confirmed first.")
            if pending.op_id != op.id or pending.params != values:
                refuse("The confirmation was for something else. Preview it again.")
            if time.time() - pending.created >= CONFIRMATION_TTL_S:
                refuse("The preview is more than 10 minutes old. Preview it again.")
            if op.fingerprint is not None:
                try:
                    now = self._call(op.fingerprint, values, 62)
                except Exception:  # noqa: BLE001
                    now = None
                if now is None or now != pending.fingerprint:
                    refuse("Something changed since the preview, so nothing was done. Preview it again.")

        future = self._pool.submit(op.run, values, self.context)
        try:
            result = future.result(timeout=op.timeout_s + 2)
            if not isinstance(result, Result):
                result = Result(Status.FAILED, "The operation returned no result.")
        except concurrent.futures.TimeoutError:
            if op.risk >= RiskLevel.LOW:  # the change may still be under way: say so, not "failed"
                result = Result(Status.UNKNOWN, f"No result after {op.timeout_s} seconds. It may still finish; "
                                                "check before trying again.")
            else:
                result = Result(Status.FAILED, f"Timed out after {op.timeout_s} seconds.")
        except Exception as exc:  # noqa: BLE001 - every failure becomes a result
            result = Result(Status.FAILED, "The operation failed.",
                            technical=f"{type(exc).__name__}: {exc}")

        if op.risk >= RiskLevel.LOW:
            result = Result(result.status, result.summary, result.sections + (self._receipt_section(op, started, result),),
                            result.technical, result.raw_output)
        receipt = Receipt(op.id, values, op.risk, started, time.time(), result.status, result.summary,
                          extra={"confirmed": True} if op.risk >= CONFIRM_AT else {})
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
