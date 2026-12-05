"""Image budget and demand lifecycle checks; use ROS container with no devices/network."""
import hashlib
import time
import unittest
import cv2
import numpy as np
import rclpy
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image, CompressedImage
from rover_preview import encode_preview, make_node, MAX_JPEG_BYTES, INPUT_TOPIC, PREVIEW_TOPIC


class PreviewTests(unittest.TestCase):
    def test_size_color_and_unchanged_source(self):
        frame=np.zeros((720,1280,3),dtype=np.uint8);frame[:,:,2]=255
        before=hashlib.sha256(frame.tobytes()).hexdigest()
        jpeg=encode_preview(frame);decoded=cv2.imdecode(np.frombuffer(jpeg,np.uint8),cv2.IMREAD_COLOR)
        self.assertLessEqual(len(jpeg),MAX_JPEG_BYTES)
        self.assertEqual(decoded.shape[:2],(360,640))
        self.assertGreater(decoded[0,0,2],240)
        self.assertEqual(before,hashlib.sha256(frame.tobytes()).hexdigest())

    def test_noisy_image_still_fits_byte_budget(self):
        frame=np.random.default_rng(42).integers(0,256,(1080,1920,3),dtype=np.uint8)
        jpeg=encode_preview(frame)
        self.assertLessEqual(len(jpeg),MAX_JPEG_BYTES)
        decoded=cv2.imdecode(np.frombuffer(jpeg,np.uint8),cv2.IMREAD_COLOR)
        self.assertLessEqual(decoded.shape[1],640);self.assertLessEqual(decoded.shape[0],360)

    def test_small_source_is_not_upscaled(self):
        frame=np.zeros((90,160,3),dtype=np.uint8)
        decoded=cv2.imdecode(np.frombuffer(encode_preview(frame),np.uint8),cv2.IMREAD_COLOR)
        self.assertEqual(decoded.shape[:2],(90,160))

    def test_no_viewer_no_input_subscription_and_one_fps_with_viewer(self):
        rclpy.init()
        preview=make_node();probe=rclpy.create_node('preview_test_probe')
        source=probe.create_publisher(Image,INPUT_TOPIC,qos_profile_sensor_data)
        images=[];times=[]
        message=Image();message.width=1280;message.height=720;message.encoding='rgb8';message.step=1280*3
        message.data=np.full((720,1280,3),100,dtype=np.uint8).tobytes()
        before=hashlib.sha256(bytes(message.data)).hexdigest()
        def spin(seconds,publish=False):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                if publish:source.publish(message)
                rclpy.spin_once(preview,timeout_sec=.02);rclpy.spin_once(probe,timeout_sec=.02)
                time.sleep(.03)
        def received(frame):images.append(frame);times.append(time.monotonic())
        try:
            spin(1.3)
            self.assertIsNone(preview.input)
            self.assertEqual(source.get_subscription_count(),0)
            viewer=probe.create_subscription(CompressedImage,PREVIEW_TOPIC,received,1)
            spin(5,publish=True)
            self.assertGreaterEqual(len(images),2);self.assertLessEqual(len(images),5)
            self.assertTrue(all(b-a>.8 for a,b in zip(times,times[1:])),times)
            self.assertTrue(all(len(i.data)<=MAX_JPEG_BYTES for i in images))
            self.assertEqual(before,hashlib.sha256(bytes(message.data)).hexdigest())
            probe.destroy_subscription(viewer)
            spin(1.5)
            self.assertIsNone(preview.input)
            self.assertIsNone(preview.latest)
            self.assertEqual(source.get_subscription_count(),0)
        finally:
            probe.destroy_node();preview.destroy_node();rclpy.shutdown()


if __name__=='__main__':unittest.main()
