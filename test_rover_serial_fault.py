"""Regression for vendor accessory serial errors escaping the guarded driver."""
import ast
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from rover_sensor_guard import Gate, LIMITS


class SerialError(Exception):
    pass


class Twist:
    def __init__(self):
        self.linear = SimpleNamespace(x=0.0)
        self.angular = SimpleNamespace(z=0.0)


def guard_class(vendor):
    # Exercise the shipped class without importing ROS or opening a serial port.
    tree = ast.parse(Path(__file__).with_name('rover_sensor_guard.py').read_text())
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == 'GuardedDriver')
    scope = {'UgvDriver': vendor, 'Gate': Gate, 'Twist': Twist, 'time': time,
             'serial': SimpleNamespace(SerialException=SerialError),
             'rclpy': SimpleNamespace(ok=lambda: True), 'json': json,
             'Bool': lambda **kw: SimpleNamespace(**kw), 'String': lambda **kw: SimpleNamespace(**kw)}
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'shipped-guard', 'exec'), scope)
    return scope['GuardedDriver']


class SerialFaultTests(unittest.TestCase):
    def make_driver(self, failure=None):
        class Vendor:
            joint_states_callback = Mock(side_effect=failure)
            led_ctrl_callback = Mock(side_effect=failure)
            cmd_vel_callback = Mock()
        driver = object.__new__(guard_class(Vendor))
        driver.gate = Gate(stable_seconds=0)
        now = time.monotonic()
        for key in LIMITS: driver.gate.observe(key, now, 0)
        self.assertTrue(driver.gate.arm(now)[0])
        driver.manual = SimpleNamespace(armed=True, reason='', halt=Mock(), holder=None)
        driver.last_command = now
        driver.last_output = (.25, 0)
        driver.last_effects = 0
        driver.manual_endpoint = None
        driver.hold_path = SimpleNamespace(exists=lambda: False)
        driver.output_pub = Mock()
        driver.pause_pub = Mock()
        driver.cancel = Mock()
        driver.cancel.service_is_ready.return_value = False
        driver.cancel_pending = None
        driver.status_pub = Mock()
        driver.status = Mock()
        logger = Mock()
        driver.get_logger = lambda: logger
        return driver, Vendor, logger

    def test_joint_and_led_errors_latch_fault_and_request_zero(self):
        for callback in ['joint_states_callback', 'led_ctrl_callback']:
            for error in [SerialError('Write timeout'), OSError('Disconnected')]:
                with self.subTest(callback=callback, error=str(error)):
                    driver, vendor, _ = self.make_driver(error)
                    getattr(driver, callback)(object())
                    self.assertEqual(driver.gate.mode, 'FAULT')
                    self.assertIn(str(error), driver.gate.reason)
                    self.assertIsNone(driver.last_command)
                    self.assertFalse(driver.manual.armed)
                    driver.manual.halt.assert_not_called()
                    zero = vendor.cmd_vel_callback.call_args.args[1]
                    self.assertEqual((zero.linear.x, zero.angular.z), (0, 0))
                    self.assertEqual(driver.last_output, (0, 0))
                    self.assertFalse(driver.pause_pub.publish.call_args.args[0].data)
                    self.assertEqual(driver.gate.command(.25, 0, time.monotonic()), (0, 0))
                    # A responsive serial port does not rearm or replay accessories.
                    getattr(vendor, callback).side_effect = None
                    getattr(driver, callback)(object())
                    self.assertEqual(getattr(vendor, callback).call_count, 1)
                    self.assertEqual(driver.gate.mode, 'FAULT')
                    driver.control()  # Executor timer can continue after the exception.
                    self.assertEqual(driver.gate.mode, 'FAULT')

    def test_failed_zero_does_not_recurse_or_claim_success(self):
        driver, vendor, logger = self.make_driver(SerialError('Write timeout'))
        vendor.cmd_vel_callback.side_effect = SerialError('Write timeout')
        driver.joint_states_callback(object())
        self.assertEqual(vendor.cmd_vel_callback.call_count, 1)
        self.assertEqual(driver.last_output, (.25, 0))  # No fabricated zero confirmation.
        self.assertEqual(driver.gate.mode, 'FAULT')
        self.assertEqual(logger.error.call_count, 1)
        driver.send_zero()
        self.assertEqual(vendor.cmd_vel_callback.call_count, 2)
        self.assertEqual(logger.error.call_count, 1)  # No repeated log flood.

    def test_success_keeps_vendor_accessory_behavior(self):
        driver, vendor, _ = self.make_driver()
        message = object()
        driver.joint_states_callback(message)
        driver.led_ctrl_callback(message)
        vendor.joint_states_callback.assert_called_once_with(driver, message)
        vendor.led_ctrl_callback.assert_called_once_with(driver, message)
        vendor.cmd_vel_callback.assert_not_called()
        self.assertEqual(driver.gate.mode, 'ARMED')


if __name__ == '__main__': unittest.main()
