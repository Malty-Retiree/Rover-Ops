"""Exercise lost replies without a ROS installation or motor operations."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
import rover_control


class ServiceStartup(unittest.TestCase):
    def setup_call(self, replies):
        # Execute the exact function shipped to the rover with a fake executor.
        source = rover_control.ROS_BASE.split('def call(', 1)[1]
        self.client = Mock()
        self.futures = []
        for reply in replies:
            future = Mock()
            future.done.return_value = reply is not None
            future.cancelled.return_value = False
            future.result.return_value = reply
            self.futures.append(future)
        self.client.call_async.side_effect = self.futures
        self.client.wait_for_service.return_value = True
        self.node = Mock()
        self.node.create_client.return_value = self.client
        clock = Mock()
        clock.monotonic.side_effect = range(100)
        self.ros = Mock()
        scope = {'n': self.node, 'rclpy': self.ros, 'time': clock}
        exec('def call(' + source, scope)
        return scope['call']

    def test_read_recovers_from_lost_first_reply(self):
        response = SimpleNamespace(values=[0.65])
        call = self.setup_call([None, response])
        self.assertIs(call('/controller_server/get_parameters', Mock()), response)
        self.assertEqual(self.client.call_async.call_count, 2)
        self.client.remove_pending_request.assert_called_once_with(self.futures[0])
        self.node.destroy_client.assert_called_once_with(self.client)

    def test_stop_can_recover_but_arm_is_never_repeated(self):
        response = SimpleNamespace(success=True)
        call = self.setup_call([None, response])
        self.assertIs(call('/sensor_guard/disarm', Mock()), response)
        call = self.setup_call([None, response])
        with self.assertRaisesRegex(RuntimeError, 'not confirmed'):
            call('/sensor_guard/arm', Mock())
        self.assertEqual(self.client.call_async.call_count, 1)

    def test_no_reply_is_bounded_and_does_not_report_success(self):
        call = self.setup_call([None, None, None])
        with self.assertRaisesRegex(RuntimeError, 'timed out'):
            call('/controller_server/get_state', Mock())
        self.assertEqual(self.client.call_async.call_count, 3)
        self.node.destroy_client.assert_called_once()

    def test_explicit_rejection_is_not_retried(self):
        call = self.setup_call([SimpleNamespace(success=False, message='Sensors stale')])
        with self.assertRaisesRegex(RuntimeError, 'Sensors stale'):
            call('/sensor_guard/arm', Mock())
        self.assertEqual(self.client.call_async.call_count, 1)
