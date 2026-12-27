"""Polling lifecycle: sample the backend on a timer while the app has focus, dispatch commands.

Ported from yafti-gtk's ControllerDriver (GPL-3.0). The timer comes from an injected
scheduler with GLib-style `timeout_add(ms, fn) -> id` (fn returning False stops it)
and `source_remove(id)`, so this module needs no UI toolkit and is tested with mocks.
"""
from __future__ import annotations

import sys
import time
from typing import Any, Callable

from lcc.input.controls import ACTIVATING_COMMANDS, ControllerInput

POLL_MS = 16


class ControllerDriver:
    def __init__(self, backend: Any, context: Callable[[], Any], dispatch: Callable[[str], None],
                 scheduler: Any, *, active: bool = True) -> None:
        self.backend, self.context, self.dispatch = backend, context, dispatch
        self.scheduler = scheduler
        self.inputs: dict[int, ControllerInput] = {}
        self.last_context = None
        self.source = None
        self.active = False
        self.closed = False
        self.failed = False
        if active:
            self.set_active(True)
        else:
            self.backend.close()

    def set_active(self, active: bool) -> None:
        if self.closed or self.failed or self.active == active:
            return
        if not active:
            self._stop()
            return
        try:
            self.backend.resume()
            self.active = True
            self.source = self.scheduler.timeout_add(POLL_MS, self.poll)
        except Exception as error:  # noqa: BLE001 - any backend failure disables gamepad input
            self._disable(error)

    def _stop(self) -> None:
        if self.source is not None:
            self.scheduler.source_remove(self.source)
            self.source = None
        self.active = False
        self.backend.close()
        self.inputs.clear()
        self.last_context = None

    def _disable(self, error: Exception) -> None:
        print(f"Warning: gamepad support disabled: {error}", file=sys.stderr)
        self.failed = True
        self._stop()

    def reset_inputs(self) -> None:
        for state in self.inputs.values():
            state.reset()

    def poll(self) -> bool:
        if not self.active or self.closed:
            return False
        try:
            context = self.context()
            if not context:
                self.set_active(False)
                return False
            samples = self.backend.sample()
            connected = {sample[0] for sample in samples}
            self.inputs = {serial: state for serial, state in self.inputs.items() if serial in connected}
            if context != self.last_context:
                self.reset_inputs()
                self.last_context = context
            pending = []
            now = time.monotonic()
            for serial, buttons, x, y, labels in samples:
                state = self.inputs.get(serial)
                if state is None:
                    state = self.inputs[serial] = ControllerInput()
                pending.extend((command, labels) for command in state.update(buttons, x, y, now))
            for command, labels in pending:
                self.backend.button_labels = labels
                self.dispatch(command)
                # An activation can change what is on screen: drop the rest of this
                # sample rather than send it into a new context.
                if command in ACTIVATING_COMMANDS or self.context() != context:
                    self.reset_inputs()
                    break
            return True
        except Exception as error:  # noqa: BLE001
            self._disable(error)
            return False

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self._stop()
