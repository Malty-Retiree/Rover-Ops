"""Small, read-only Nav2 feedback relay for the Humble ROS bridge."""
import json
import time

INPUT_TOPIC = '/navigate_to_pose/_action/feedback'
OUTPUT_TOPIC = '/rover/navigation/feedback'


def feedback_payload(message):
    f = message.feedback
    def duration(value):
        return {'sec': int(value.sec), 'nanosec': int(value.nanosec)}
    return {'goal_id': {'uuid': [int(v) for v in message.goal_id.uuid]}, 'feedback': {
        'distance_remaining': float(f.distance_remaining),
        'navigation_time': duration(f.navigation_time),
        'estimated_time_remaining': duration(f.estimated_time_remaining),
        'number_of_recoveries': int(f.number_of_recoveries)}}


def make_node():
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from nav2_msgs.action import NavigateToPose
    from std_msgs.msg import String
    class Relay(Node):
        def __init__(self):
            super().__init__('rover_navigation_feedback')
            self.publisher = self.create_publisher(String, OUTPUT_TOPIC, 1)
            self.latest = None
            self.received = 0.0
            self.subscription = self.create_subscription(
                NavigateToPose.Impl.FeedbackMessage, INPUT_TOPIC, self.receive, qos_profile_sensor_data)
            self.timer = self.create_timer(1.0, self.tick)
        def receive(self, message):
            self.latest, self.received = message, time.monotonic()
        def tick(self):
            message, self.latest = self.latest, None
            if message is None or time.monotonic()-self.received > 2 or self.publisher.get_subscription_count()==0:
                return
            try:
                payload=json.dumps(feedback_payload(message),allow_nan=False,separators=(',', ':'))
            except (ValueError,TypeError,OverflowError):
                return
            self.publisher.publish(String(data=payload))
    return Relay()


def main():
    import rclpy
    rclpy.init();node=make_node()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():rclpy.shutdown()


if __name__=='__main__':main()
