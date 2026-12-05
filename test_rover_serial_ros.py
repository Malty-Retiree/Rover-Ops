"""Run only in an isolated container: actual ROS/vendor code, fake serial only."""
import json
import sys
import time
from pathlib import Path


def exercise(driver):
    import rclpy
    import serial
    from ugv_bringup import ugv_driver
    from sensor_msgs.msg import JointState
    from std_msgs.msg import Float32MultiArray, String
    from rclpy.qos import QoSProfile, DurabilityPolicy
    assert driver.get_namespace().startswith('/rover_guard_test_serial')
    assert type(ugv_driver.ser).__name__ == 'FakeSerial'
    observer = rclpy.create_node('serial_fault_observer')
    states = []
    subscription = observer.create_subscription(String, 'sensor_guard/status',
        lambda msg: states.append(json.loads(msg.data)),
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
    records = []
    fault_types = set()
    failure_all = [False]

    def write(data):
        command = json.loads(data.decode())
        records.append(command)
        if failure_all[0] or command.get('T') in fault_types:
            raise serial.SerialTimeoutException('Injected write timeout')
        return len(data)

    ugv_driver.ser.write = write
    joint = JointState()
    joint.name = ['pt_base_link_to_pt_link1', 'pt_link1_to_pt_link2']
    joint.position = [0.0, 0.0]
    light = Float32MultiArray(data=[0.0, 0.0])

    def healthy_arm():
        now = time.monotonic()
        for key in ['scan', 'camera', 'odom', 'mapping']:
            driver.gate.observe(key, now, 0)
        driver.gate.healthy_since = now - 1
        assert driver.gate.arm(now)[0]

    def observe():
        end = time.monotonic() + .8
        while time.monotonic() < end:
            rclpy.spin_once(driver, timeout_sec=.02)
            rclpy.spin_once(observer, timeout_sec=.02)

    try:
        for kind, callback, message in [(134, driver.joint_states_callback, joint),
                                        (132, driver.led_ctrl_callback, light)]:
            states.clear()
            healthy_arm()
            fault_types.add(kind)
            before = len(records)
            callback(message)
            assert driver.gate.mode == 'FAULT'
            assert not driver.manual.armed
            assert driver.last_output == (0.0, 0.0)
            assert len(records) == before + 2, records[before:]
            assert records[-1]['X'] == 0 and records[-1]['Z'] == 0
            fault_types.clear()
            callback(message)
            assert len(records) == before + 2, 'Accessory replayed while faulted'
            observe()
            assert states and states[-1]['mode'] == 'FAULT', states[-3:]
            assert 'Injected write timeout' in states[-1]['reason']
            assert states[-1]['test_transport'] is True
            assert driver.gate.mode == 'FAULT', 'Serial recovery automatically rearmed'
            print('PASS: actual vendor callback', kind, 'timeout contained; zero requested; ROS status responsive; fault latched', flush=True)
        healthy_arm()
        fault_types.add(134)
        failure_all[0] = True
        before = len(records)
        driver.joint_states_callback(joint)
        assert len(records) == before + 2, 'Unbounded retry after failed zero'
        observe()
        assert states[-1]['mode'] == 'FAULT'
        failure_all[0] = False
        fault_types.clear()
        observe()
        assert driver.gate.mode == 'FAULT'
        assert all(c.get('T') != '13' or (c['X'] == 0 and c['Z'] == 0) for c in records)
        print('PASS: persistent serial outage keeps ROS executor alive; no recursion or automatic rearm; no nonzero motor writes', flush=True)
    finally:
        failure_all[0] = False
        fault_types.clear()
        observer.destroy_node()


if __name__ == '__main__':
    # Fake transport replaces serial.Serial before the vendor import opens a port.
    guard_path = Path(sys.argv[1])
    sys.path.insert(0, str(guard_path.parent))
    sys.path.insert(0, '/home/ws/ugv_ws')
    import importlib.util
    import rclpy
    spec = importlib.util.spec_from_file_location('serial_fix_candidate', guard_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.argv = [str(guard_path), '--test-transport', '--ros-args', '-r', '__ns:=/rover_guard_test_serial']
    rclpy.spin = exercise
    module.main()
