"""Typed parameter schemas.

Operations never receive free text. Each parameter has a type with a strict
validator; anything that does not match is rejected before the backend runs.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping


class ParamError(ValueError):
    """A parameter failed validation. The message is safe to show the user."""


@dataclass(frozen=True)
class Choice:
    """One value from a fixed list."""

    name: str
    label: str
    choices: tuple[str, ...]

    def validate(self, value: Any) -> str:
        if not isinstance(value, str) or value not in self.choices:
            raise ParamError(f"{self.label}: choose one of {', '.join(self.choices)}")
        return value


@dataclass(frozen=True)
class IntRange:
    name: str
    label: str
    minimum: int
    maximum: int

    def validate(self, value: Any) -> int:
        # bool is an int subclass; reject it explicitly.
        if isinstance(value, bool) or not isinstance(value, int):
            raise ParamError(f"{self.label}: must be a whole number")
        if not self.minimum <= value <= self.maximum:
            raise ParamError(f"{self.label}: must be between {self.minimum} and {self.maximum}")
        return value


@dataclass(frozen=True)
class Identifier:
    """A name such as a Flatpak app ID or a systemd unit.

    Must match `pattern` in full, must not start with '-' (so it can never be
    read as a command-line option), and may not contain path separators,
    whitespace, control characters or '..'.
    """

    name: str
    label: str
    pattern: str
    max_length: int = 255

    def validate(self, value: Any) -> str:
        if not isinstance(value, str) or not value:
            raise ParamError(f"{self.label}: a value is required")
        if len(value) > self.max_length:
            raise ParamError(f"{self.label}: too long")
        if value.startswith("-"):
            raise ParamError(f"{self.label}: may not start with '-'")
        if ".." in value or "/" in value or "\\" in value:
            raise ParamError(f"{self.label}: may not contain path characters")
        if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
            raise ParamError(f"{self.label}: may not contain spaces or control characters")
        if not re.fullmatch(self.pattern, value):
            raise ParamError(f"{self.label}: not a valid value")
        return value


# Common identifier shapes, kept deliberately narrow.
FLATPAK_APP_ID = r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_-]+){2,}"
SYSTEMD_UNIT = r"[A-Za-z0-9:_.@-]+\.(service|socket|timer|target|mount|path)"


@dataclass(frozen=True)
class ParamSchema:
    params: tuple[Choice | IntRange | Identifier, ...] = ()

    def validate(self, values: Mapping[str, Any] | None) -> dict[str, Any]:
        """Return validated values, or raise ParamError.

        Unknown keys are rejected so a caller cannot smuggle extra arguments.
        """
        values = dict(values or {})
        known = {p.name for p in self.params}
        unknown = set(values) - known
        if unknown:
            raise ParamError(f"Unexpected parameter(s): {', '.join(sorted(unknown))}")
        out: dict[str, Any] = {}
        for p in self.params:
            if p.name not in values:
                raise ParamError(f"{p.label}: a value is required")
            out[p.name] = p.validate(values[p.name])
        return out


NO_PARAMS = ParamSchema()


def first_values(schema: "ParamSchema", offered: dict) -> tuple[dict | None, str]:
    """Phase 7 self-test: the first value for each parameter, from the list the operation offers,
    or else a fixed list's own first value. Returns (values, "") or (None, label of the missing one)."""
    values = {}
    for p in schema.params:
        items = offered.get(p.name) or []
        if items:
            values[p.name] = items[0][0]
        elif isinstance(p, Choice) and p.choices:
            values[p.name] = p.choices[0]
        else:
            return None, p.label
    return values, ""
