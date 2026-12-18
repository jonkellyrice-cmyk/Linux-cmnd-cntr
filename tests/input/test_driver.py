"""Polling lifecycle and focus gating with mocked backends (ported from yafti-gtk's DriverTests)."""
import unittest
from unittest.mock import Mock, patch

import lcc.input.driver as driver_module
from lcc.input.driver import ControllerDriver


class DriverTests(unittest.TestCase):
    def setUp(self):
        self.backend = Mock()
        self.backend.sample.return_value = [(1, set(), 0, 0, {})]
        self.scheduler = Mock()
        self.scheduler.timeout_add.return_value = 42
        self.context = "main"
        self.commands = []
        self.driver = ControllerDriver(self.backend, lambda: self.context, self.commands.append, self.scheduler)
        self.driver.poll()

    def test_focus_gates_input_and_release(self):
        self.context = None
        self.backend.sample.return_value = [(1, {"confirm"}, 0, 0, {})]
        self.driver.poll()
        self.context = "main"
        self.driver.set_active(True)
        self.driver.poll()
        self.assertEqual(self.commands, [])
        self.backend.sample.return_value = [(1, set(), 0, 0, {})]
        self.driver.poll()
        self.backend.sample.return_value = [(1, {"confirm"}, 0, 0, {})]
        self.driver.poll()
        self.driver.poll()
        self.assertEqual(self.commands, ["confirm"])

    def test_disconnect_and_reconnect_held_button(self):
        self.backend.sample.return_value = []
        self.driver.poll()
        self.backend.sample.return_value = [(2, {"back"}, 0, 0, {})]
        self.driver.poll()
        self.assertEqual(self.commands, [])
        self.backend.sample.return_value = [(2, set(), 0, 0, {})]
        self.driver.poll()
        self.backend.sample.return_value = [(2, {"back"}, 0, 0, {})]
        self.driver.poll()
        self.assertEqual(self.commands, ["back"])

    def test_modal_context_requires_release(self):
        self.context = "dialog"
        self.backend.sample.return_value = [(1, {"confirm"}, 0, 0, {})]
        self.driver.poll()
        self.assertEqual(self.commands, [])

    def test_activation_discards_remaining_commands(self):
        self.backend.sample.return_value = [(1, {"confirm", "next_tab"}, 0, 0, {})]
        self.driver.poll()
        self.assertEqual(self.commands, ["confirm"])

    def test_pause_stops_sampling_and_timer(self):
        calls = self.backend.sample.call_count
        self.context = None
        self.assertFalse(self.driver.poll())
        self.assertFalse(self.driver.poll())
        self.assertEqual(self.backend.sample.call_count, calls)
        self.scheduler.source_remove.assert_called_once_with(42)
        self.backend.close.assert_called_once()
        self.assertEqual(self.driver.inputs, {})

    def test_resume_is_idempotent_and_close_is_permanent(self):
        self.driver.set_active(False)
        self.backend.resume.reset_mock()
        self.driver.set_active(True)
        self.driver.set_active(True)
        self.backend.resume.assert_called_once()
        self.driver.close()
        self.driver.set_active(True)
        self.assertFalse(self.driver.poll())
        self.backend.resume.assert_called_once()

    def test_initially_inactive_has_no_timer(self):
        scheduler = Mock()
        backend = Mock()
        driver = ControllerDriver(backend, lambda: None, Mock(), scheduler, active=False)
        scheduler.timeout_add.assert_not_called()
        backend.close.assert_called_once()
        self.assertFalse(driver.poll())

    def test_resume_failure_is_not_retried(self):
        self.driver.set_active(False)
        self.backend.resume.side_effect = RuntimeError("resume failed")
        self.backend.resume.reset_mock()
        with patch("sys.stderr"):
            self.driver.set_active(True)
            self.driver.set_active(True)
        self.backend.resume.assert_called_once()
        self.assertTrue(self.driver.failed)
        self.assertIsNone(self.driver.source)

    def test_hotplug_while_paused_requires_neutral_on_return(self):
        self.driver.set_active(False)
        self.backend.sample.return_value = [(2, {"confirm"}, .8, 0, {})]
        self.driver.set_active(True)
        self.driver.poll()
        self.backend.sample.return_value = [(2, set(), .8, 0, {})]
        self.driver.poll()
        self.assertEqual(self.commands, [])
        self.backend.sample.return_value = [(2, set(), 0, 0, {})]
        self.driver.poll()
        self.backend.sample.return_value = [(2, {"confirm"}, 0, 0, {})]
        self.driver.poll()
        self.assertEqual(self.commands, ["confirm"])

    def test_cleanup(self):
        self.driver.close()
        self.driver.close()
        self.scheduler.source_remove.assert_called_once_with(42)

    def test_backend_failure_stops_timer(self):
        self.backend.sample.side_effect = RuntimeError("device error")
        with patch("sys.stderr"):
            self.assertFalse(self.driver.poll())
        self.backend.close.assert_called_once()
        self.assertIsNone(self.driver.source)

    def test_all_controllers_have_independent_button_edges(self):
        self.backend.sample.return_value = [(1, set(), 0, 0, {}), (2, set(), 0, 0, {"confirm": 5})]
        self.driver.poll()
        self.backend.sample.return_value = [(1, {"next_tab"}, 0, 0, {}), (2, {"previous_tab"}, 0, 0, {"confirm": 5})]
        self.driver.poll()
        self.driver.poll()
        self.assertEqual(self.commands, ["next_tab", "previous_tab"])
        self.assertEqual(self.backend.button_labels, {"confirm": 5})

    def test_unrelated_disconnect_preserves_held_button_state(self):
        self.backend.sample.return_value = [(1, set(), 0, 0, {}), (2, set(), 0, 0, {})]
        self.driver.poll()
        self.backend.sample.return_value = [(2, {"next_tab"}, 0, 0, {})]
        self.driver.poll()
        self.driver.poll()
        self.assertEqual(self.commands, ["next_tab"])
        self.assertEqual(set(self.driver.inputs), {2})

    def test_simultaneous_confirm_does_not_activate_twice(self):
        self.backend.sample.return_value = [(1, set(), 0, 0, {}), (2, set(), 0, 0, {})]
        self.driver.poll()
        self.backend.sample.return_value = [(1, {"confirm"}, 0, 0, {}), (2, {"confirm"}, 0, 0, {})]
        self.driver.poll()
        self.driver.poll()
        self.assertEqual(self.commands, ["confirm"])

    def test_idle_controller_does_not_block_other_controller_repeat(self):
        self.backend.sample.return_value = [(1, set(), 0, 0, {}), (2, set(), 0, 0, {})]
        self.driver.poll()
        self.backend.sample.return_value = [(1, set(), 0, 0, {}), (2, {"down"}, 0, 0, {})]
        with patch.object(driver_module.time, "monotonic", side_effect=[0, .35, .451]):
            for _ in range(3):
                self.driver.poll()
        self.assertEqual(self.commands, ["down", "down", "down"])

    def test_distinct_controllers_keep_simultaneous_navigation(self):
        self.backend.sample.return_value = [(1, set(), 0, 0, {}), (2, set(), 0, 0, {})]
        self.driver.poll()
        self.backend.sample.return_value = [(1, {"down"}, 0, 0, {}), (2, {"down"}, 0, 0, {})]
        self.driver.poll()
        self.assertEqual(self.commands, ["down", "down"])

    def test_toggle_startup_is_not_a_command(self):
        self.backend.sample.return_value = [(1, {"toggle_startup"}, 0, 0, {})]
        self.driver.poll()
        self.driver.poll()
        self.assertEqual(self.commands, [])


if __name__ == "__main__":
    unittest.main()
