import threading
import unittest
from unittest.mock import patch
from joystick_service import Rehearsal, JoystickService


class JoystickRehearsalTests(unittest.TestCase):
    def setUp(self):
        self.engine = Rehearsal()
        self.axes = [0] * 6
        self.buttons = [0] * 6

    def step(self, now=0):
        result = self.engine.step(self.axes, self.buttons, now)
        self.assertTrue(result['preview_only'])
        self.assertFalse(result['motor_output_enabled'])
        return result

    def ready(self):
        self.step(0)
        self.step(1.1)
        self.buttons[1] = 1
        self.assertEqual(self.step(1.2)['state'], 'READY')
        self.buttons[1] = 0
        self.step(1.3)

    def active(self):
        self.ready()
        self.assertEqual(self.step(1.4)['state'], 'READY')

    def test_startup_and_reconnect_never_become_ready_with_held_buttons(self):
        self.buttons[0] = 1
        self.assertEqual(self.step(0)['state'], 'LOCKED')
        self.assertEqual(self.step(5)['forward_preview_mps'], 0)
        self.buttons[1] = 1
        self.assertEqual(self.step(6)['state'], 'LOCKED')

    def test_ready_requires_neutral_and_settling_then_deliberate_enable(self):
        self.axes[0] = -19000
        self.step(0)
        self.buttons[1] = 1
        self.assertEqual(self.step(5)['state'], 'LOCKED')
        self.axes[0] = 0
        self.buttons[1] = 0
        self.step(6)
        self.buttons[1] = 1
        self.assertEqual(self.step(6.2)['state'], 'LOCKED')
        self.buttons[1] = 0
        self.step(7.1)
        self.buttons[1] = 1
        self.assertEqual(self.step(7.2)['state'], 'READY')

    def test_travel_twist_sign_limits_and_deadzone(self):
        self.active()
        self.axes[1], self.axes[3] = -32767, 32767
        r = self.step(1.5)
        self.assertEqual((r['forward_preview_mps'], r['yaw_preview_rad_s']), (0.1, -0.25))
        self.axes[1], self.axes[3] = 32767, -32767
        r = self.step(1.6)
        self.assertEqual((r['forward_preview_mps'], r['yaw_preview_rad_s']), (-0.1, 0.25))
        self.axes[1], self.axes[3] = 1000, -1000
        r = self.step(1.7)
        self.assertEqual((r['forward_preview_mps'], r['yaw_preview_rad_s']), (0, 0))

    def test_throttle_jitter_never_affects_neutral_or_output(self):
        self.active()
        for value in (-32767, -22072, 0, 18336, 29881, 32767):
            self.axes[2] = value
            r = self.step(2)
            self.assertTrue(r['neutral'])
            self.assertEqual(r['forward_preview_mps'], 0)
            self.assertFalse(r['throttle_assigned'])

    def test_centering_stops_and_ready_persists(self):
        self.active();self.axes[1] = -32767
        self.assertEqual(self.step(2)['forward_preview_mps'], .1)
        self.axes[1] = 0;r = self.step(2.1)
        self.assertEqual(r['state'], 'READY')
        self.assertEqual(r['forward_preview_mps'], 0)

    def test_mode_or_stop_edges_survive_between_network_frames(self):
        self.active();start=self.step(1.5)
        self.buttons[4]=1;stopped=self.step(1.53)
        self.assertGreater(stopped['safety_epoch'],start['safety_epoch'])

    def test_ready_selection_drives_sticks_without_trigger(self):
        self.ready()
        self.axes[1] = -10000
        self.assertEqual(self.step(1.4)['state'], 'READY')
        self.assertGreater(self.step(1.5)['forward_preview_mps'], 0)
        self.assertEqual(self.step(1.6)['state'], 'READY')

    def test_stop_wins_over_ready_and_enable_and_stays_latched(self):
        self.active()
        self.axes[1] = -32767
        self.buttons[4] = self.buttons[1] = 1
        r = self.step(2)
        self.assertEqual(r['state'], 'STOPPED')
        self.assertEqual(r['forward_preview_mps'], 0)
        self.buttons[4] = 0
        self.assertEqual(self.step(3)['state'], 'STOPPED')
        self.buttons = [0] * 6
        self.axes = [0] * 6
        self.assertEqual(self.step(4)['state'], 'STOPPED')
        self.buttons[1] = 1
        self.assertEqual(self.step(5.1)['state'], 'READY')

    def test_mode_refused_while_active_and_clears_ready(self):
        self.active()
        self.axes[1] = -32767
        self.step(1.45)
        self.buttons[5] = 1
        r = self.step(2)
        self.assertEqual((r['state'], r['mode']), ('LOCKED', 'Drive'))
        self.assertEqual(r['forward_preview_mps'], 0)

    def test_camera_mode_is_exclusive_and_requires_ready(self):
        self.step(0)
        self.buttons[5] = 1
        r = self.step(1.1)
        self.assertEqual((r['state'], r['mode']), ('LOCKED', 'Camera'))
        self.buttons[5] = 0
        self.step(1.2)
        self.buttons[1] = 1
        self.step(1.3)
        self.buttons[1] = 0
        self.step(1.4)
        self.buttons[0] = 1
        self.step(1.5)
        self.axes = [32767, -32767, 0, 32767, 0, 0]
        r = self.step(1.6)
        self.assertEqual((r['camera_right_preview'], r['camera_up_preview']), (1, 1))
        self.assertEqual((r['forward_preview_mps'], r['yaw_preview_rad_s']), (0, 0))

    def test_invalid_samples_are_rejected(self):
        for axes, buttons in [([0]*5, [0]*6), ([0]*6, [2]*6), ([float('nan')]*6, [0]*6)]:
            with self.assertRaises(ValueError):self.engine.step(axes, buttons, 1)

    def test_stale_reader_and_disconnect_never_show_nonzero_preview(self):
        service = JoystickService(threading.Event())
        with patch('joystick_service.time.monotonic', return_value=10):
            service.publish({'forward_preview_mps': 0.1})
        with patch('joystick_service.time.monotonic', return_value=10.6):
            r = service.snapshot()
        self.assertFalse(r['connected'])
        self.assertEqual(r['forward_preview_mps'], 0)
        self.assertEqual(r['state'], 'UNAVAILABLE')


if __name__ == '__main__':
    unittest.main()
