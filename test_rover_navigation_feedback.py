"""Read-only relay tests. Run in a hardware-free, network-isolated ROS container."""
import json
import time
import unittest
import rclpy
from nav2_msgs.action import NavigateToPose
from std_msgs.msg import String
from rclpy.qos import qos_profile_sensor_data
from rover_navigation_feedback import make_node,feedback_payload,INPUT_TOPIC,OUTPUT_TOPIC


class FeedbackTests(unittest.TestCase):
    def message(self,seconds=10):
        m=NavigateToPose.Impl.FeedbackMessage()
        m.goal_id.uuid=list(range(16))
        m.feedback.distance_remaining=2.5
        m.feedback.navigation_time.sec=seconds
        m.feedback.estimated_time_remaining.sec=15
        m.feedback.number_of_recoveries=2
        return m

    def test_payload_only_contains_small_numeric_feedback_and_goal_id(self):
        value=feedback_payload(self.message())
        self.assertEqual(set(value),{'goal_id','feedback'})
        self.assertEqual(set(value['feedback']),{'distance_remaining','navigation_time','estimated_time_remaining','number_of_recoveries'})
        self.assertLess(len(json.dumps(value)),512)
        self.assertEqual(value['goal_id']['uuid'],list(range(16)))

    def test_actual_ros_feedback_message_one_hz_no_stale_replay(self):
        rclpy.init();relay=make_node();probe=rclpy.create_node('nav_feedback_test_probe')
        source=probe.create_publisher(NavigateToPose.Impl.FeedbackMessage,INPUT_TOPIC,qos_profile_sensor_data)
        frames=[];times=[]
        viewer=None
        def spin(seconds,publish=False):
            end=time.monotonic()+seconds;sequence=0
            while time.monotonic()<end:
                if publish:source.publish(self.message(10+sequence));sequence+=1
                rclpy.spin_once(relay,timeout_sec=.02);rclpy.spin_once(probe,timeout_sec=.02);time.sleep(.03)
        def receive(m):frames.append(json.loads(m.data));times.append(time.monotonic())
        try:
            relay.receive(self.message());relay.tick()
            self.assertIsNone(relay.latest)
            viewer=probe.create_subscription(String,OUTPUT_TOPIC,receive,1)
            spin(1.2)
            self.assertEqual(frames,[]) # Old/no-viewer feedback is not replayed.
            spin(3.5,publish=True)
            self.assertGreaterEqual(len(frames),2);self.assertLessEqual(len(frames),4)
            self.assertTrue(all(b-a>.8 for a,b in zip(times,times[1:])))
            self.assertEqual(frames[-1]['feedback']['distance_remaining'],2.5)
            old=len(frames)
            invalid=self.message();invalid.feedback.distance_remaining=float('nan')
            relay.receive(invalid);relay.tick()
            spin(1.2)
            self.assertEqual(len(frames),old)
        finally:
            probe.destroy_node();relay.destroy_node();rclpy.shutdown()


if __name__=='__main__':unittest.main()
