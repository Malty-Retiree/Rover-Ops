#!/usr/bin/env python3
"""Latched sensor interlock at the rover's serial motor-command boundary.

Production starts DISARMED. A charging hold blocks arming. No automatic resume.
--test-transport uses a fake serial port and requires an isolated ROS namespace.
"""
import json
import math
import os
import sys
import time
from pathlib import Path
from rover_speed import load_profile, validate_speed
from rover_manual import ManualLease, LocalEndpoint

LIMITS = {'scan': 2.5, 'camera': 3.0, 'odom': 2.0, 'mapping': 6.0}


class Gate:
    def __init__(self, stable_seconds=10.0, forward_limit=0.25):
        self.forward_limit = validate_speed(forward_limit)
        self.mode = 'DISARMED'
        self.reason = 'Operator arm required'
        self.seen = {}
        self.healthy_since = None
        self.stable_seconds = stable_seconds

    def observe(self, name, now, stamp_age):
        self.seen[name] = (now, stamp_age)

    def bad_sources(self, now):
        bad = []
        for name, limit in LIMITS.items():
            sample = self.seen.get(name)
            if sample is None:
                bad.append(name + ': missing')
                continue
            received, initial_age = sample
            age = now - received
            source_age = initial_age + age
            if not math.isfinite(initial_age) or initial_age < -1 or age > limit or source_age > limit:
                bad.append(name + ': stale/invalid frame')
        return bad

    def tick(self, now, charging=False):
        bad = self.bad_sources(now)
        if bad or charging:
            self.healthy_since = None
        elif self.healthy_since is None:
            self.healthy_since = now
        if self.mode == 'ARMED' and (bad or charging):
            self.mode = 'FAULT'
            self.reason = 'Charging hold' if charging else '; '.join(bad)
        return self.mode

    def arm(self, now, charging=False):
        self.tick(now, charging)
        if charging:
            return False, 'Charging hold: disconnect lead and explicitly clear operator hold first'
        bad = self.bad_sources(now)
        if bad:
            return False, '; '.join(bad)
        if self.healthy_since is None or now - self.healthy_since < self.stable_seconds:
            return False, f'Need {self.stable_seconds:g}s continuously healthy sensors'
        self.mode, self.reason = 'ARMED', 'Operator armed'
        return True, self.reason

    def disarm(self):
        self.mode, self.reason = 'DISARMED', 'Operator disarmed'

    def command(self, x, z, now, charging=False):
        self.tick(now, charging)
        if self.mode != 'ARMED':
            return 0.0, 0.0
        if not math.isfinite(x) or not math.isfinite(z):
            self.mode, self.reason = 'FAULT', 'Non-finite velocity command'
            return 0.0, 0.0
        # Preserve the vendor driver's angular minimum, with explicit ceilings.
        x, z = max(-0.10, min(self.forward_limit, x)), max(-0.35, min(0.35, z))
        if x == 0 and 0 < abs(z) < 0.2:
            z = math.copysign(0.2, z)
        return x, z


def main():
    test_mode = '--test-transport' in sys.argv
    if test_mode:
        sys.argv.remove('--test-transport')
    import rclpy
    from rclpy.qos import qos_profile_sensor_data, QoSProfile, DurabilityPolicy
    from geometry_msgs.msg import Twist
    from sensor_msgs.msg import LaserScan, CameraInfo
    from nav_msgs.msg import Odometry
    from rtabmap_msgs.msg import Info
    from action_msgs.msg import GoalStatusArray
    from action_msgs.srv import CancelGoal
    from std_msgs.msg import Bool, String
    from std_srvs.srv import Trigger
    import serial
    if test_mode:
        class FakeSerial:
            def __init__(self, *args, **kwargs):
                self.write_timeout = 0.1
            def write(self, data):
                return len(data)
            def close(self):
                pass
        serial.Serial = FakeSerial
    # Import only here: the vendor module opens /dev/ttyAMA0 at import time.
    from ugv_bringup.ugv_driver import UgvDriver, ser
    ser.write_timeout = 0.1
    rclpy.init()

    class GuardedDriver(UgvDriver):
        def __init__(self):
            self.gate = Gate(stable_seconds=0.5 if test_mode else 10.0,
                             forward_limit=0.25 if test_mode else load_profile())
            self.last_command = None
            self.last_effects = 0.0
            self.goal_active = False
            self.cancel_pending = None
            self.low_voltage = False
            self.last_output = (0.0, 0.0)
            self.manual = None
            self.manual_endpoint = None
            super().__init__('ugv_driver')
            self.destroy_subscription(self.cmd_vel_sub_)
            self.cmd_vel_sub_ = self.create_subscription(Twist, 'cmd_vel', self.cmd_vel_callback, 1)
            if test_mode and not self.get_namespace().startswith('/rover_guard_test'):
                raise RuntimeError('Fake transport requires /rover_guard_test namespace')
            self.hold_path = Path('/tmp/rover_guard_test.charging' if test_mode else
                                  '/home/ws/ugv_ws/rover_charging.lock')
            qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
            self.status_pub = self.create_publisher(String, 'sensor_guard/status', qos)
            self.output_pub = self.create_publisher(Twist, 'sensor_guard/output', 10)
            self.pause_pub = self.create_publisher(Bool, 'explore/resume', 10)
            self.cancel = self.create_client(CancelGoal, 'navigate_to_pose/_action/cancel_goal')
            self.source_subs = []
            for key, topic, typ in [('scan','scan',LaserScan), ('camera','oak/rgb/camera_info',CameraInfo),
                                    ('odom','odom',Odometry), ('mapping','info',Info)]:
                self.source_subs.append(self.create_subscription(
                    typ, topic, lambda msg,k=key:self.heartbeat(k,msg), qos_profile_sensor_data))
            self.goal_sub = self.create_subscription(GoalStatusArray, 'navigate_to_pose/_action/status',
                self.goals, QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL))
            self.arm_srv = self.create_service(Trigger, 'sensor_guard/arm', self.arm)
            self.disarm_srv = self.create_service(Trigger, 'sensor_guard/disarm', self.disarm)
            self.control_timer = self.create_timer(0.05, self.control)
            self.status_timer = self.create_timer(0.5, self.status)
            self.send_zero()
            self.manual = ManualLease(self.manual_stop, self.manual_arm,
                lambda: {'guard_mode': self.gate.mode, 'guard_reason': self.gate.reason,
                         'bad_sources': self.gate.bad_sources(time.monotonic()),
                         'charging_hold': self.hold_path.exists(), 'test_transport': test_mode,
                         'last_output': self.last_output})
            self.manual_endpoint = LocalEndpoint(self.manual,
                '/tmp/rover_guard_test.manual.sock' if test_mode else '/home/ws/ugv_ws/.rover-manual.sock')
            self.send_zero()

        def heartbeat(self, key, msg):
            stamp = msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9
            ros_now = self.get_clock().now().nanoseconds / 1e9
            valid=True
            if key=='scan':
                valid=len(msg.ranges)>=10 and msg.angle_increment>0 and msg.range_max>msg.range_min>=0 and any(not math.isnan(v) for v in msg.ranges)
            elif key=='camera':
                valid=msg.width>0 and msg.height>0 and msg.k[0]>0 and msg.k[4]>0
            elif key=='odom':
                p=msg.pose.pose.position;q=msg.pose.pose.orientation
                valid=all(math.isfinite(v) for v in [p.x,p.y,p.z,q.x,q.y,q.z,q.w,msg.twist.twist.linear.x,msg.twist.twist.angular.z]) and abs(q.x*q.x+q.y*q.y+q.z*q.z+q.w*q.w-1)<0.1
            elif key=='mapping':
                valid=msg.ref_id>0
            self.gate.observe(key, time.monotonic(), ros_now-stamp if valid else math.nan)

        def goals(self, msg):
            self.goal_active = any(g.status in (1,2,3) for g in msg.status_list)

        def send(self, x, z):
            msg = Twist();msg.linear.x = float(x);msg.angular.z = float(z)
            try:
                UgvDriver.cmd_vel_callback(self, msg)
                self.last_output = (x, z)
                if rclpy.ok():self.output_pub.publish(msg)
            except Exception as e:
                self.serial_fault(e)

        def serial_fault(self, error):
            reason = 'Serial write failed: ' + str(error)
            changed = self.gate.mode != 'FAULT' or self.gate.reason != reason
            self.gate.mode, self.gate.reason = 'FAULT', reason
            self.last_command = None
            if self.manual is not None:
                # Do not call halt(): its Stop callback disarms and could clear the fault.
                self.manual.armed = False
                self.manual.reason = reason
            if changed:
                self.get_logger().error(reason)

        def joint_states_callback(self, msg):
            self.accessory_write(UgvDriver.joint_states_callback, msg)

        def led_ctrl_callback(self, msg):
            self.accessory_write(UgvDriver.led_ctrl_callback, msg)

        def accessory_write(self, callback, msg):
            if self.gate.mode == 'FAULT':
                return
            try:
                callback(self, msg)
            except (serial.SerialException, OSError) as error:
                self.serial_fault(error)
                # A failed accessory write must stop autonomy too. Never retry the
                # accessory request or recursively retry a failed zero command.
                self.send_zero()
                self.stop_effects()

        def send_zero(self):
            self.send(0.0, 0.0)

        def cmd_vel_callback(self, msg):
            # Manual lease owns the motor boundary, never a competing cmd_vel publisher.
            if self.manual is not None and self.manual.holder is not None:
                return
            now = time.monotonic();self.last_command = now
            self.send(*self.gate.command(msg.linear.x, msg.angular.z, now, self.hold_path.exists()))

        def voltage_callback(self, msg):
            # Avoid the vendor's blocking audio/sleep callback inside the safety executor.
            self.low_voltage = 0.1 < msg.data < 9.0
            if self.low_voltage:
                self.gate.mode, self.gate.reason = 'FAULT', 'Base voltage below 9 V'
                self.send_zero()

        def arm(self, request, response):
            if self.manual is not None and self.manual.holder is not None:
                response.success=False;response.message='Manual owner active; autonomous arm refused'
                return response
            if self.low_voltage:
                response.success=False;response.message='Base voltage below 9 V';return response
            response.success, response.message = self.gate.arm(time.monotonic(), self.hold_path.exists())
            self.status();return response

        def disarm(self, request, response):
            if self.manual is not None:
                self.manual.halt('Operator guard Stop; explicit manual arm required')
            self.gate.disarm();self.last_effects=0;self.send_zero();self.stop_effects()
            response.success=True;response.message='Disarmed; explicit arm required'
            self.status();return response

        def manual_stop(self, reason):
            self.gate.disarm();self.gate.reason=reason
            self.last_command=None
            self.send_zero()
            if rclpy.ok():self.stop_effects()

        def manual_arm(self):
            if self.low_voltage:
                return False, 'Base voltage below 9 V'
            if self.goal_active:
                self.stop_effects()
                return False, 'Navigation goal still active; wait for cancellation before manual arm'
            return self.gate.arm(time.monotonic(), self.hold_path.exists())

        def stop_effects(self):
            self.pause_pub.publish(Bool(data=False))
            if self.cancel.service_is_ready() and (self.cancel_pending is None or self.cancel_pending.done()):
                self.cancel_pending=self.cancel.call_async(CancelGoal.Request())

        def control(self):
            now = time.monotonic();before = self.gate.mode
            if self.manual_endpoint is not None:
                self.manual_endpoint.poll(now)
            self.gate.tick(now, self.hold_path.exists())
            if self.manual is not None and self.manual.armed and self.gate.mode != 'ARMED':
                self.manual.halt(self.gate.reason)
            if self.gate.mode != 'ARMED':
                self.send_zero()
                if now-self.last_effects>=1.0:
                    self.stop_effects();self.last_effects=now
            elif self.manual is not None and self.manual.holder is not None:
                self.send(*self.gate.command(*self.manual.output(now), now, self.hold_path.exists()))
                if now-self.last_effects>=1.0:
                    self.stop_effects();self.last_effects=now
            elif self.last_command is None or now-self.last_command>0.4:
                self.send_zero()  # Upstream command-stream timeout, even with healthy sensors.
            if self.gate.mode != before:
                self.get_logger().error('INTERLOCK '+self.gate.mode+': '+self.gate.reason)
                self.status()

        def status(self):
            now=time.monotonic()
            d={'mode':self.gate.mode,'reason':self.gate.reason,'charging_hold':self.hold_path.exists(),
               'forward_limit_mps':self.gate.forward_limit,
               'test_transport':test_mode,'bad_sources':self.gate.bad_sources(now),
               'receive_age':{k:round(now-v[0],3) for k,v in self.gate.seen.items()},
               'last_output':self.last_output,'command_timeout':self.last_command is None or now-self.last_command>0.4}
            if self.manual is not None:
                d.update(self.manual.status(now))
            d['control_owner']='DEBHYPE_MANUAL' if self.manual is not None and self.manual.holder is not None else 'AUTONOMY' if self.gate.mode=='ARMED' else 'NONE'
            self.status_pub.publish(String(data=json.dumps(d)))

    driver = None
    try:
        driver = GuardedDriver()
        rclpy.spin(driver)
    except KeyboardInterrupt:
        pass
    finally:
        if driver is not None:
            driver.send_zero()
            if driver.manual_endpoint is not None:driver.manual_endpoint.close()
            driver.destroy_node()
        ser.close()
        if rclpy.ok():rclpy.shutdown()


if __name__ == '__main__':
    main()
