"""Turn raw gamepad state into navigation commands, and name the buttons for the legend.

Ported from yafti-gtk's ControllerInput (GPL-3.0). Pure: no SDL, no Qt.
"""
from __future__ import annotations

# Commands a button press can produce, in the order they are reported.
# Phase 2: D-pad left/right change the focused choice; Y toggles a favourite.
BUTTON_COMMANDS = ("back", "confirm", "focus_search", "previous_tab", "next_tab",
                   "left", "right", "toggle_favourite")
# Commands that may change what is on screen; the driver drops the rest of a sample after one.
ACTIVATING_COMMANDS = ("confirm", "back", "focus_search")

DEAD_ZONE = 0.35
FIRST_REPEAT_S = 0.350
REPEAT_S = 0.100

# SDL_GamepadButtonLabel values -> printed glyphs (Xbox letters, then PlayStation shapes).
_GLYPHS = {1: "Ⓐ", 2: "Ⓑ", 3: "Ⓧ", 4: "Ⓨ", 5: "✕", 6: "○", 7: "▢", 8: "△"}
_DEFAULT_GLYPHS = {"confirm": "Ⓐ", "back": "Ⓑ", "focus_search": "Ⓧ", "toggle_favourite": "Ⓨ"}


def button_glyph(command: str, labels: dict | None = None) -> str:
    """The glyph printed on the button for `command`; Xbox glyphs when the device does not say."""
    return _GLYPHS.get((labels or {}).get(command), _DEFAULT_GLYPHS[command])


def legend_text(labels: dict | None = None) -> str:
    run, back, search, fav = (button_glyph(c, labels) for c in ("confirm", "back", "focus_search", "toggle_favourite"))
    return f"↑↓ Move · ←→ Choose · {run} Run · {back} Back · {search} Search · {fav} Favourite · LB/RB Categories"


class ControllerInput:
    """Edge detection and auto-repeat for one gamepad.

    After a reset, nothing is reported until the pad has been seen at rest, so a
    button held while focus changed (or while the pad was plugged in) never fires.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.armed = False
        self.previous: set[str] = set()
        self.direction: str | None = None
        self.repeat_at = 0.0

    def update(self, buttons: set[str], x: float, y: float, now: float) -> list[str]:
        direction = None
        if "up" in buttons:
            direction = "up"
        elif "down" in buttons:
            direction = "down"
        elif abs(y) >= DEAD_ZONE and abs(y) >= abs(x):
            direction = "down" if y > 0 else "up"
        if not self.armed:
            self.armed = not buttons and direction is None
            return []
        commands: list[str] = []
        if direction != self.direction:
            if direction:
                commands.append(direction)
                self.repeat_at = now + FIRST_REPEAT_S
        elif direction and now >= self.repeat_at:
            commands.append(direction)
            self.repeat_at = now + REPEAT_S
        self.direction = direction
        for command in BUTTON_COMMANDS:
            if command in buttons and command not in self.previous:
                commands.append(command)
        self.previous = set(buttons)
        return commands
