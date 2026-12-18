"""SDL3 adapter against a mocked library (ported from yafti-gtk's SDLTests). No SDL needed."""
import ctypes
import os
import unittest
from unittest.mock import Mock, patch

import lcc.input.sdl as sdl_module
from lcc.input.sdl import SDLGamepad


class SDLTests(unittest.TestCase):
    def setUp(self):
        self.sdl = Mock()
        self.sdl.SDL_InitSubSystem.return_value = True
        self.sdl.SDL_GetGamepadAxis.return_value = 0
        self.sdl.SDL_GetGamepadButton.return_value = False
        self.sdl.SDL_GamepadConnected.return_value = True
        self.sdl.SDL_OpenGamepad.side_effect = lambda device: 123 if device == 7 else None
        self.ids = (ctypes.c_uint32 * 2)(7, 0)

        def enumerate_devices(count):
            ctypes.cast(count, ctypes.POINTER(ctypes.c_int))[0] = 1
            return self.ids

        self.sdl.SDL_GetGamepads.side_effect = enumerate_devices
        with patch.object(sdl_module.ctypes, "CDLL", return_value=self.sdl), patch.object(sdl_module.ctypes.util, "find_library", return_value="SDL3"):
            self.backend = SDLGamepad()

    def test_typed_bindings_and_single_subsystem(self):
        self.sdl.SDL_InitSubSystem.assert_called_once_with(0x2000)
        self.assertEqual(self.sdl.SDL_GetGamepadAxis.restype, ctypes.c_int16)
        self.assertEqual(self.sdl.SDL_GetGamepadButton.restype, ctypes.c_bool)
        self.sdl.SDL_SetJoystickEventsEnabled.assert_called_once_with(False)

    def test_reconnect_even_when_pointer_reused(self):
        first = self.backend.sample()
        self.sdl.SDL_GamepadConnected.return_value = False
        second = self.backend.sample()
        self.assertNotEqual(first[0][0], second[0][0])
        self.sdl.SDL_CloseGamepad.assert_called_once_with(123)
        self.assertEqual(self.sdl.SDL_free.call_count, 2)

    def test_resume_reopens_devices_with_new_serial(self):
        first = self.backend.sample()
        self.backend.close()
        self.backend.resume()
        self.backend.resume()
        second = self.backend.sample()
        self.assertNotEqual(first[0][0], second[0][0])
        self.assertEqual(self.sdl.SDL_InitSubSystem.call_count, 2)
        self.assertEqual(self.sdl.SDL_OpenGamepad.call_count, 2)

    def test_cleanup_is_idempotent(self):
        self.backend.sample()
        self.backend.close()
        self.backend.close()
        self.sdl.SDL_CloseGamepad.assert_called_once_with(123)
        self.sdl.SDL_QuitSubSystem.assert_called_once_with(0x2000)

    def test_opens_and_reads_all_connected_controllers(self):
        self.sdl.SDL_OpenGamepad.side_effect = lambda device: {7: 123, 8: 456}[device]

        def enumerate_devices(count):
            ctypes.cast(count, ctypes.POINTER(ctypes.c_int))[0] = 2
            return (ctypes.c_uint32 * 3)(7, 8, 0)

        self.sdl.SDL_GetGamepads.side_effect = enumerate_devices
        self.sdl.SDL_GetGamepadButton.side_effect = lambda handle, button: handle == 456 and button == 0
        samples = self.backend.sample()
        self.assertEqual(len(samples), 2)
        self.assertEqual(samples[0][1], set())
        self.assertEqual(samples[1][1], {"confirm"})
        self.backend.sample()
        self.assertEqual(self.sdl.SDL_OpenGamepad.call_count, 2)
        self.backend.close()
        self.sdl.SDL_CloseGamepad.assert_any_call(123)
        self.sdl.SDL_CloseGamepad.assert_any_call(456)

    def test_hotplug_device_is_discovered_through_event_pump(self):
        devices = []

        def enumerate_devices(count):
            ctypes.cast(count, ctypes.POINTER(ctypes.c_int))[0] = len(devices)
            return (ctypes.c_uint32 * (len(devices) + 1))(*devices, 0)

        self.sdl.SDL_GetGamepads.side_effect = enumerate_devices
        self.assertEqual(self.backend.sample(), [])
        self.sdl.SDL_PumpEvents.side_effect = lambda: devices.append(7) if not devices else None
        samples = self.backend.sample()
        self.assertEqual(len(samples), 1)
        self.sdl.SDL_OpenGamepad.assert_called_once_with(7)
        self.sdl.SDL_FlushEvents.assert_called_with(0, 0xFFFF)

    def test_preserves_sdl_default_filtering_and_user_environment(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(sdl_module.ctypes.util, "find_library", return_value="SDL3"), patch.object(sdl_module.ctypes, "CDLL", return_value=self.sdl):
            SDLGamepad().close()
            self.assertNotIn("SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD", os.environ)
        for value in ("0", "1"):
            with patch.dict(os.environ, {"SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD": value}), patch.object(sdl_module.ctypes, "CDLL", return_value=self.sdl):
                SDLGamepad().close()
                self.assertEqual(os.environ["SDL_GAMECONTROLLER_ALLOW_STEAM_VIRTUAL_GAMEPAD"], value)

    def test_missing_library(self):
        with patch.object(sdl_module.ctypes, "CDLL", side_effect=OSError("missing")):
            with self.assertRaises(OSError):
                SDLGamepad()

    def test_init_failure(self):
        self.sdl.SDL_InitSubSystem.return_value = False
        self.sdl.SDL_GetError.return_value = b"failed"
        with patch.object(sdl_module.ctypes, "CDLL", return_value=self.sdl):
            with self.assertRaisesRegex(RuntimeError, "failed"):
                SDLGamepad()
        self.sdl.SDL_QuitSubSystem.assert_called_once()


if __name__ == "__main__":
    unittest.main()
