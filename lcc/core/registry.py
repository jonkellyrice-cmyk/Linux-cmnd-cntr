"""The operation registry: the only list of things the application can do.

Operations are Python objects defined in trusted code (lcc/operations). There
is no way to add or change one from configuration files.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Mapping, Sequence

from lcc.core.model import Effect, Result, RiskLevel
from lcc.core.params import NO_PARAMS, ParamSchema


class Category(Enum):
    STORAGE = "Storage"
    HARDWARE = "Hardware"
    GRAPHICS = "Graphics"
    PROCESSES = "Processes"
    NETWORK = "Network"
    SOFTWARE = "Software"
    SYSTEM = "System"
    MAINTENANCE = "Maintenance"  # Phase 3: changes things; off unless the app is started with maintenance on
    ADVANCED = "Advanced"  # Phase 4: high risk; off unless the app is started in Advanced Mode


class Reversibility(Enum):
    NOT_APPLICABLE = "Nothing is changed"
    NONE = "Cannot be undone"
    UNDO = "Can be undone"
    ROLLBACK = "A rollback is available"


# A runner receives validated parameters and a context object (backends,
# platform facts) and returns a structured Result.
Runner = Callable[[Mapping[str, Any], Any], Result]
# Phase 2: for parameters picked from a list the app reads at run time (e.g. installed
# services), returns {param name: [(value, label), ...]}. Read-only, like the runner.
# The list is what the UI offers; the service still validates every value by its type.
ChoicesProvider = Callable[[Any], Mapping[str, Sequence[tuple[str, str]]]]

_ID_PATTERN = re.compile(r"[a-z]+(\.[a-z0-9_]+)+")


@dataclass(frozen=True)
class Operation:
    id: str
    title: str
    category: Category
    summary: str
    risk: RiskLevel
    effects: tuple[Effect, ...]
    run: Runner
    params: ParamSchema = NO_PARAMS
    timeout_s: int = 20
    reversible: Reversibility = Reversibility.NOT_APPLICABLE
    # Plain description of the mechanism, shown under "Technical details".
    technical: str = ""
    preview: Callable[[Mapping[str, Any], Any], Result] | None = None
    keywords: tuple[str, ...] = field(default_factory=tuple)
    choices: ChoicesProvider | None = None
    # Phase 3: a short read-only description of the state an operation acts on (e.g. the
    # deployment a rollback would boot). Taken at preview and again just before running;
    # if it differs, the service refuses to run.
    fingerprint: Callable[[Mapping[str, Any], Any], str] | None = None
    # Phase 3: how to undo or recover, in plain words, for the receipt.
    undo_hint: str = ""
    # Phase 5 (destructive only): the exact text the person must type to confirm, taken from
    # the target at preview time (e.g. a disk's name and size), read-only.
    confirm_phrase: Callable[[Mapping[str, Any], Any], str] | None = None
    # For an operation that must act on exactly what was previewed (the app's self-update): the
    # service calls this instead of `run`, with the fingerprint the person confirmed, after
    # checking it still matches. `run` is then only a refusal, for any other caller.
    run_confirmed: Callable[[Mapping[str, Any], Any, str], Result] | None = None


class RegistryError(Exception):
    pass


class Registry:
    def __init__(self) -> None:
        self._ops: dict[str, Operation] = {}

    def register(self, op: Operation) -> Operation:
        if not _ID_PATTERN.fullmatch(op.id):
            raise RegistryError(f"bad operation id {op.id!r}")
        if op.id in self._ops:
            raise RegistryError(f"duplicate operation id {op.id!r}")
        if not op.title or not op.summary:
            raise RegistryError(f"{op.id}: title and summary are required")
        if not isinstance(op.risk, RiskLevel):
            raise RegistryError(f"{op.id}: risk must be a RiskLevel")
        if op.risk >= RiskLevel.MODERATE and op.preview is None:
            raise RegistryError(f"{op.id}: moderate-risk and higher operations need a preview")
        if op.risk == RiskLevel.READ_ONLY and op.reversible is not Reversibility.NOT_APPLICABLE:
            raise RegistryError(f"{op.id}: read-only operations change nothing")
        if op.risk >= RiskLevel.MODERATE and op.fingerprint is None:
            raise RegistryError(f"{op.id}: moderate-risk and higher operations need a fingerprint, so the "
                                "target is checked again just before the change")
        if op.run_confirmed is not None and (op.risk < RiskLevel.MODERATE or op.fingerprint is None):
            raise RegistryError(f"{op.id}: only a confirmed operation with a fingerprint can run what was confirmed")
        if op.risk >= RiskLevel.HIGH and (op.fingerprint is None or not op.undo_hint):
            raise RegistryError(f"{op.id}: high-risk operations need a fingerprint and an undo hint")
        if op.risk >= RiskLevel.DESTRUCTIVE and op.confirm_phrase is None:
            raise RegistryError(f"{op.id}: destructive operations need a typed confirmation phrase")
        if op.risk < RiskLevel.DESTRUCTIVE and op.confirm_phrase is not None:
            raise RegistryError(f"{op.id}: a typed confirmation is only for destructive operations")
        if op.risk >= RiskLevel.LOW and op.reversible is Reversibility.NOT_APPLICABLE:
            raise RegistryError(f"{op.id}: an operation that changes something must say whether it can be undone")
        if op.timeout_s <= 0 or op.timeout_s > 3600:
            raise RegistryError(f"{op.id}: timeout out of range")
        if op.choices is not None and not op.params.params:
            raise RegistryError(f"{op.id}: a choices list needs parameters to choose")
        self._ops[op.id] = op
        return op

    def get(self, op_id: str) -> Operation:
        try:
            return self._ops[op_id]
        except KeyError:
            raise RegistryError(f"unknown operation {op_id!r}") from None

    def all(self) -> list[Operation]:
        return list(self._ops.values())

    def by_category(self, category: Category) -> list[Operation]:
        return [op for op in self._ops.values() if op.category is category]

    def search(self, text: str) -> list[Operation]:
        words = text.lower().split()
        if not words:
            return self.all()

        def haystack(op: Operation) -> str:
            return " ".join((op.title, op.summary, op.category.value, *op.keywords)).lower()

        return [op for op in self._ops.values() if all(w in haystack(op) for w in words)]
