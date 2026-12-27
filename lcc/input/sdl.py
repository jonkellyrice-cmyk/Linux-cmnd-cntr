"""Read gamepads through the system's SDL3 library (ctypes). Input only: SDL opens no windows.

Ported from yafti-gtk's SDLGamepad (GPL-3.0). It only reads button and stick state and
never asks for rumble. It also tells SDL not to change player or home lights and not to
switch PlayStation controllers to their extended reports (OUTPUT_HINTS). SDL's own
drivers may still send a controller its usual setup message when it is opened, as every
SDL game does. With Steam running, Steam's virtual controller can be seen as well as the
real one; both move the same focus.
"""
from __future__ import annotations

import ctypes
import ctypes.util


OUTPUT_HINTS = {
    b"SDL_JOYSTICK_ENHANCED_REPORTS": b"0",
    b"SDL_JOYSTICK_HIDAPI_PS5_PLAYER_LED": b"0",
    b"SDL_JOYSTICK_HIDAPI_SWITCH_HOME_LED": b"0",
    b"SDL_JOYSTICK_HIDAPI_SWITCH_PLAYER_LED": b"0",
    b"SDL_JOYSTICK_HIDAPI_JOYCON_HOME_LED": b"0",
}


class SDLGamepad:
    # Command -> SDL_GamepadButton (positional: SOUTH, EAST, WEST, NORTH, LEFT/RIGHT_SHOULDER, DPAD_*).
    BUTTONS = {"confirm": 0, "back": 1, "focus_search": 2, "toggle_favourite": 3, "previous_tab": 9, "next_tab": 10,
               "up": 11, "down": 12, "left": 13, "right": 14}
    LABELLED = ("confirm", "back", "focus_search", "toggle_favourite")
    INIT_GAMEPAD = 0x00002000

    def __init__(self) -> None:
        library = ctypes.util.find_library("SDL3") or "libSDL3.so.0"
        self.sdl = ctypes.CDLL(library)
        self.gamepads: dict[int, tuple[int, int, dict]] = {}
        self.connection_serial = 0
        self.button_labels: dict = {}
        self.initialized = False
        signatures = {
            "SDL_SetHint": (ctypes.c_bool, [ctypes.c_char_p, ctypes.c_char_p]),
            "SDL_InitSubSystem": (ctypes.c_bool, [ctypes.c_uint32]),
            "SDL_QuitSubSystem": (None, [ctypes.c_uint32]),
            "SDL_GetError": (ctypes.c_char_p, []),
            "SDL_UpdateGamepads": (None, []),
            "SDL_PumpEvents": (None, []),
            "SDL_FlushEvents": (None, [ctypes.c_uint32, ctypes.c_uint32]),
            "SDL_SetGamepadEventsEnabled": (None, [ctypes.c_bool]),
            "SDL_SetJoystickEventsEnabled": (None, [ctypes.c_bool]),
            "SDL_GetGamepads": (ctypes.POINTER(ctypes.c_uint32), [ctypes.POINTER(ctypes.c_int)]),
            "SDL_free": (None, [ctypes.c_void_p]),
            "SDL_OpenGamepad": (ctypes.c_void_p, [ctypes.c_uint32]),
            "SDL_CloseGamepad": (None, [ctypes.c_void_p]),
            "SDL_GamepadConnected": (ctypes.c_bool, [ctypes.c_void_p]),
            "SDL_GetGamepadButton": (ctypes.c_bool, [ctypes.c_void_p, ctypes.c_int]),
            "SDL_GetGamepadButtonLabel": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_int]),
            "SDL_GetGamepadAxis": (ctypes.c_int16, [ctypes.c_void_p, ctypes.c_int]),
        }
        for name, (result, arguments) in signatures.items():
            function = getattr(self.sdl, name)
            function.restype, function.argtypes = result, arguments
        self.resume()

    def resume(self) -> None:
        if self.initialized:
            return
        # The app decides when to poll; SDL has no window of its own to track focus.
        self.sdl.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
        for name, value in OUTPUT_HINTS.items():
            self.sdl.SDL_SetHint(name, value)
        if not self.sdl.SDL_InitSubSystem(self.INIT_GAMEPAD):
            error = self.sdl.SDL_GetError()
            self.sdl.SDL_QuitSubSystem(self.INIT_GAMEPAD)
            raise RuntimeError(error.decode("utf-8", errors="replace") if error else "SDL initialization failed")
        self.initialized = True
        self.sdl.SDL_SetGamepadEventsEnabled(False)
        self.sdl.SDL_SetJoystickEventsEnabled(False)

    def sample(self) -> list[tuple[int, set[str], float, float, dict]]:
        """(serial, pressed commands, stick x, stick y, button labels) for each connected pad."""
        # Hot-plug notices arrive through the event pump even with button events off.
        self.sdl.SDL_PumpEvents()
        self.sdl.SDL_UpdateGamepads()
        self.sdl.SDL_FlushEvents(0, 0xFFFF)
        for device, (handle, _serial, _labels) in list(self.gamepads.items()):
            if not self.sdl.SDL_GamepadConnected(handle):
                self.sdl.SDL_CloseGamepad(handle)
                del self.gamepads[device]
        count = ctypes.c_int()
        ids = self.sdl.SDL_GetGamepads(ctypes.byref(count))
        try:
            if ids:
                for index in range(count.value):
                    device = ids[index]
                    if device in self.gamepads:
                        continue
                    handle = self.sdl.SDL_OpenGamepad(device)
                    if handle:
                        self.connection_serial += 1
                        labels = {command: self.sdl.SDL_GetGamepadButtonLabel(handle, self.BUTTONS[command])
                                  for command in self.LABELLED}
                        self.gamepads[device] = (handle, self.connection_serial, labels)
        finally:
            if ids:
                self.sdl.SDL_free(ids)
        samples = []
        for handle, serial, labels in self.gamepads.values():
            buttons = {name for name, button in self.BUTTONS.items() if self.sdl.SDL_GetGamepadButton(handle, button)}
            x = self.sdl.SDL_GetGamepadAxis(handle, 0) / 32768.0
            y = self.sdl.SDL_GetGamepadAxis(handle, 1) / 32768.0
            samples.append((serial, buttons, x, y, labels))
        return samples

    def close(self) -> None:
        for handle, _serial, _labels in self.gamepads.values():
            self.sdl.SDL_CloseGamepad(handle)
        self.gamepads.clear()
        if self.initialized:
            self.sdl.SDL_QuitSubSystem(self.INIT_GAMEPAD)
            self.initialized = False
