"""Demand-driven, bounded JPEG preview. Never changes camera or mapping inputs."""
import time

MAX_WIDTH = 640
MAX_HEIGHT = 360
MAX_JPEG_BYTES = 32 * 1024
PREVIEW_TOPIC = '/rover/preview/image/compressed'
INPUT_TOPIC = '/oak/rgb/image_rect'


def encode_preview(frame):
    import cv2
    height, width = frame.shape[:2]
    scale = min(1.0, MAX_WIDTH/width, MAX_HEIGHT/height)
    if scale < 1:
        frame = cv2.resize(frame, (max(1, int(width*scale)), max(1, int(height*scale))), interpolation=cv2.INTER_AREA)
    # Enforce the byte budget even for unusually detailed/noisy scenes.
    for _ in range(8):
        for quality in (45, 35, 25):
            ok, encoded = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
            if ok and encoded.nbytes <= MAX_JPEG_BYTES:
                return encoded.tobytes()
        height, width = frame.shape[:2]
        frame = cv2.resize(frame, (max(1, width//2), max(1, height//2)), interpolation=cv2.INTER_AREA)
    raise ValueError('Preview could not fit its JPEG byte budget')


def make_node():
    from cv_bridge import CvBridge
    from rclpy.node import Node
    from rclpy.qos import qos_profile_sensor_data
    from sensor_msgs.msg import Image, CompressedImage

    class Preview(Node):
        def __init__(self):
            super().__init__('rover_preview')
            self.bridge = CvBridge()
            self.publisher = self.create_publisher(CompressedImage, PREVIEW_TOPIC, 1)
            self.input = None
            self.latest = None
            self.received = 0.0
            self.last_error = 0.0
            self.timer = self.create_timer(1.0, self.tick)

        def receive(self, message):
            self.latest, self.received = message, time.monotonic()

        def tick(self):
            if self.publisher.get_subscription_count() == 0:
                if self.input is not None:
                    self.destroy_subscription(self.input)
                    self.input = None
                self.latest = None
                return
            if self.input is None:
                self.input = self.create_subscription(Image, INPUT_TOPIC, self.receive, qos_profile_sensor_data)
                return
            message = self.latest
            if message is None or time.monotonic()-self.received > 2:
                return
            self.latest = None
            try:
                frame = self.bridge.imgmsg_to_cv2(message, desired_encoding='bgr8')
                preview = CompressedImage()
                preview.header = message.header
                preview.format = 'jpeg'
                preview.data = encode_preview(frame)
                self.publisher.publish(preview)
            except Exception as error:
                if time.monotonic()-self.last_error >= 10:
                    self.get_logger().warning('Preview frame skipped: '+str(error))
                    self.last_error = time.monotonic()
    return Preview()


def main():
    import rclpy
    rclpy.init()
    node = make_node()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__': main()
