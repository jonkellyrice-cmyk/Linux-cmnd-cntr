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
from lcc.core.params import ParamError, first_values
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

# Phase 5: the destructive-operation framework. DESTRUCTIVE is above MAX_ENABLED_RISK and stays
# refused unless an operation's ID is in this list. Each entry is the owner's approval of one
# operation, given in a reviewed change after that operation was tested on loop devices in a VM.
# It is a constant in code, never a setting. It ships EMPTY: no destructive operation is on.
DESTRUCTIVE_APPROVED: frozenset[str] = frozenset()
DESTRUCTIVE_TTL_S = 120  # the person confirms what they just saw, not something from earlier
PHRASE_MAX = 200


def phrase_is_typeable(phrase: object) -> bool:
    """A confirmation phrase must look on screen exactly like what is typed: printable ASCII
    and plain spaces only, not blank, at most PHRASE_MAX characters. Pure."""
    return (isinstance(phrase, str) and bool(phrase.strip()) and len(phrase) <= PHRASE_MAX
            and all(" " <= ch <= "~" for ch in phrase))


def destructive_allowed() -> bool:
    return bool(DESTRUCTIVE_APPROVED)


@dataclass(frozen=True)
class _Pending:
    op_id: str
    params: dict
    fingerprint: str | None
    created: float  # time.monotonic(): a change of the clock neither stretches nor ends a confirmation
    phrase: str | None = None  # Phase 5: what the person must type, for destructive operations


def _as_dict(params) -> dict:
    """Parameters for the audit log, even when they are not a mapping (they are refused anyway)."""
    try:
        return dict(params or {})
    except (TypeError, ValueError):
        return {"unreadable_parameters": repr(params)[:200]}


class OperationRefused(Exception):
    """The service will not run this operation. Message is user-facing."""


class OperationService:
    def __init__(self, registry: Registry, context: Any, audit: AuditLog | None = None,
                 max_risk: RiskLevel = RiskLevel.READ_ONLY) -> None:
        destructive_ok = max_risk is RiskLevel.DESTRUCTIVE and destructive_allowed()
        if not isinstance(max_risk, RiskLevel) or (max_risk > MAX_ENABLED_RISK and not destructive_ok):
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
        if op.risk >= RiskLevel.DESTRUCTIVE and op.id not in DESTRUCTIVE_APPROVED:
            raise OperationRefused(f"“{op.title}” has not been approved.")
        if op.preview is None:
            raise OperationRefused(f"“{op.title}” has no preview.")
        try:
            values = op.params.validate(params)
        except ParamError as exc:
            raise OperationRefused(str(exc)) from None
        try:
            result = self._call(op.preview, values, op.timeout_s + 2 if op.timeout_s < 60 else 62)
            fingerprint = self._call(op.fingerprint, values, 62) if op.fingerprint else None
            phrase = self._call(op.confirm_phrase, values, 62) if op.confirm_phrase else None
        except concurrent.futures.TimeoutError:
            return Result(Status.FAILED, "The preview could not be made in time."), ""
        except Exception as exc:  # noqa: BLE001
            return Result(Status.FAILED, "The preview could not be made.",
                          technical=f"{type(exc).__name__}: {exc}"), ""
        if not isinstance(result, Result) or result.status in (Status.FAILED, Status.UNSUPPORTED):
            return (result if isinstance(result, Result) else Result(Status.FAILED, "No preview.")), ""
        if op.confirm_phrase is not None and not phrase_is_typeable(phrase):
            return Result(Status.FAILED, "No confirmation text could be made for this target."), ""
        token = secrets.token_urlsafe(16)
        with self._lock:
            now = time.monotonic()
            self._pending = {k: p for k, p in self._pending.items() if now - p.created < CONFIRMATION_TTL_S}
            self._pending[token] = _Pending(op.id, values, fingerprint, now, phrase)
        return result, token

    def check_preview(self, op_id: str) -> tuple[Result, str]:
        """Phase 7 self-test: make a changing operation's read-only preview and fingerprint, to
        see that they work on this computer, whatever this session allows. This reads what
        Maintenance and Advanced Mode would read (their lists, previews and targets), and only
        that: no confirmation token is made, so nothing can be run from it. Low, moderate and
        high operations only; never destructive. The first value offered for each list is used;
        callers cannot pass their own. Each check is written to the activity log. Returns the
        preview and a note about the fingerprint."""
        started = time.time()
        try:
            op = self.registry.get(op_id)
        except RegistryError as exc:
            raise OperationRefused(str(exc)) from None
        if not RiskLevel.LOW <= op.risk <= MAX_ENABLED_RISK:
            raise OperationRefused(f"“{op.title}” is not checked this way.")
        if op.preview is None:
            raise OperationRefused(f"“{op.title}” has no preview.")
        result, target, values = self._check_preview(op)
        self.audit.record(Receipt(op.id, values, op.risk, started, time.time(), result.status,
                                  f"Self-test: preview only, nothing changed. {result.summary}",
                                  extra={"self_test": True, "target": target}))
        return result, target

    def _check_preview(self, op) -> tuple[Result, str, dict]:
        values: dict[str, Any] = {}
        if op.params.params:
            offered, message = self._read_choices(op)
            first, missing = first_values(op.params, offered)
            if first is None:
                return (Result(Status.UNSUPPORTED, message or f"No “{missing}” to choose from on this computer."),
                        "not read", values)
            values = first
        try:
            values = op.params.validate(values)
        except ParamError as exc:
            return Result(Status.FAILED, "The values offered could not be understood.", technical=str(exc)), "not read", values
        try:
            result = self._call(op.preview, values, op.timeout_s + 2 if op.timeout_s < 60 else 62)
        except concurrent.futures.TimeoutError:
            return Result(Status.FAILED, "The preview could not be made in time."), "not read", values
        except Exception as exc:  # noqa: BLE001
            return Result(Status.FAILED, "The preview could not be made.",
                          technical=f"{type(exc).__name__}: {exc}"), "not read", values
        if not isinstance(result, Result):
            return Result(Status.FAILED, "No preview."), "not read", values
        if op.fingerprint is None or result.status in (Status.FAILED, Status.UNSUPPORTED):
            return result, ("not needed" if op.fingerprint is None else "not read"), values
        try:
            first = self._call(op.fingerprint, values, 62)
            second = self._call(op.fingerprint, values, 62)
        except Exception as exc:  # noqa: BLE001 - includes timeouts
            return result, f"could not be read ({type(exc).__name__})", values
        return result, ("read, and the same twice" if first == second else "read, but changed between two reads"), values

    def phrase_for(self, token: str) -> str | None:
        """Phase 5: the text the person must type to confirm this preview (destructive only)."""
        with self._lock:
            pending = self._pending.get(token)
        return pending.phrase if pending else None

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
            confirmation: str | None = None, typed: str | None = None) -> tuple[Result, Receipt]:
        started = time.time()
        try:
            op = self.registry.get(op_id)
        except RegistryError as exc:
            self.audit.record(Receipt(str(op_id)[:200], _as_dict(params), RiskLevel.READ_ONLY, started, time.time(),
                                      Status.FAILED, str(exc), refused=True, extra={"unknown_operation": True}))
            raise OperationRefused(str(exc)) from None

        def refuse(reason: str) -> None:
            self.audit.record(Receipt(op.id, _as_dict(params), op.risk, started, time.time(),
                                      Status.FAILED, reason, refused=True))
            raise OperationRefused(reason)

        if op.risk > self.max_risk:
            refuse(f"“{op.title}” is a {op.risk.label.lower()} operation, "
                   "which this version of the app does not allow.")
        if op.risk >= RiskLevel.DESTRUCTIVE and op.id not in DESTRUCTIVE_APPROVED:
            refuse(f"“{op.title}” has not been approved.")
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
            ttl = DESTRUCTIVE_TTL_S if op.risk >= RiskLevel.DESTRUCTIVE else CONFIRMATION_TTL_S
            if time.monotonic() - pending.created >= ttl:
                refuse(f"The preview is more than {ttl // 60} minutes old. Preview it again.")
            if op.risk >= RiskLevel.DESTRUCTIVE:
                if op.fingerprint is None or pending.fingerprint is None:
                    refuse("This operation cannot check its target, so it will not run.")
                if not pending.phrase or typed != pending.phrase:
                    refuse("The confirmation text did not match, so nothing was done. Preview it again.")
            def target_unchanged() -> bool:
                try:
                    return self._call(op.fingerprint, values, 62) == pending.fingerprint
                except Exception:  # noqa: BLE001
                    return False

            if op.fingerprint is None:  # the registry already insists; never rely on that alone
                refuse("This operation cannot check its target, so it will not run.")
            if not target_unchanged():
                refuse("Something changed since the preview, so nothing was done. Preview it again.")
            if op.risk >= RiskLevel.DESTRUCTIVE:
                gate = getattr(self.context, "fresh_auth", None)
                try:
                    ok, why = gate.authorize(op.title) if gate is not None else (False, "no permission check")
                except Exception as exc:  # noqa: BLE001 - fail closed
                    ok, why = False, f"{type(exc).__name__}: {exc}"
                if ok is not True:
                    refuse(f"The administrator password was not confirmed ({why}), so nothing was done.")
                # The password prompt can stay open for minutes: check the time and the target once more.
                if time.monotonic() - pending.created >= ttl:
                    refuse(f"The preview is more than {ttl // 60} minutes old. Preview it again.")
                if not target_unchanged():
                    refuse("Something changed while waiting for the password, so nothing was done.")

        if op.run_confirmed is not None and op.risk >= CONFIRM_AT:  # the registry insists on both
            future = self._pool.submit(op.run_confirmed, values, self.context, pending.fingerprint)
        else:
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
                          extra=({"confirmed": True, "typed_confirmation": True, "fresh_authentication": True}
                                 if op.risk >= RiskLevel.DESTRUCTIVE else
                                 {"confirmed": True} if op.risk >= CONFIRM_AT else {}))
        if not self.audit.record(receipt) and op.risk >= RiskLevel.LOW:
            result = Result(result.status, result.summary + " (This could not be written to the activity log.)",
                            result.sections, result.technical, result.raw_output)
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
        return self._read_choices(op)

    def _read_choices(self, op) -> tuple[dict[str, list[tuple[str, str]]], str]:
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
