"""Validated accessory operations; the active driver retains serial ownership."""
import json
import math
import urllib.parse
import urllib.request
from pathlib import Path


def validate(action, payload):
    if action not in {'accessory_status','lights','gimbal','gimbal_stop','camera_start'}:
        raise ValueError('Unknown accessory operation')
    if not isinstance(payload, dict):
        raise ValueError('Invalid accessory request')
    expected = {'lights': {'chassis', 'head'}, 'gimbal': {'pan', 'tilt'}}.get(action, set())
    if set(payload) != expected:
        raise ValueError('Unexpected accessory parameters')
    limits = {'chassis': (0, 255), 'head': (0, 255), 'pan': (-90, 90), 'tilt': (-30, 60)}
    for name, value in payload.items():
        low, high = limits[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError('Invalid ' + name + ' value')
    if action == 'lights' and any(int(v) != v for v in payload.values()):
        raise ValueError('Light brightness must be a whole number')
    return payload


def stock_running(run):
    return bool(run(['pgrep', '-f', '^/home/ws/ugv_rpi/ugv-env/bin/python /home/ws/ugv_rpi/app[.]py$'], check=False).stdout.strip())


def factory_command(command):
    encoded = urllib.parse.urlencode({'command': 'base -c ' + json.dumps(command, separators=(',', ':'))}).encode()
    request = urllib.request.Request('http://127.0.0.1:5000/send_command', data=encoded)
    with urllib.request.urlopen(request, timeout=5) as response:
        result = json.load(response)
    if result.get('status') != 'success':
        raise RuntimeError('Factory interface did not accept the accessory request')


def perform(action, payload, run, docker, ros_base):
    validate(action, payload)
    factory = stock_running(run)
    if factory:
        # Do not send commands if a second chassis owner is present.
        container = run(['sudo', '-n', 'docker', 'exec', 'ugv_rpi_ros_humble', 'pgrep', '-f', 'rover_sensor_guard.py|ugv_bringup/ugv_driver'], check=False)
        if container.returncode == 0:
            raise RuntimeError('Conflicting chassis controllers detected; accessory command refused')
        import yaml
        config = yaml.safe_load(Path('/home/ws/ugv_rpi/config.yaml').read_text())
        gimbal = config.get('base_config', {}).get('module_type') == 2
        if action == 'accessory_status':
            return {'mode': 'factory', 'lights_available': True, 'gimbal_available': gimbal,
                    'gimbal_reason': 'Ready' if gimbal else 'Pan-tilt is not enabled in the rover hardware configuration',
                    'message': 'Standard control interface ready'}
        if action == 'camera_start':
            return {'message': 'Standard camera stream requested; waiting for live frames'}
        if action == 'lights':
            factory_command({'T': 132, 'IO4': payload['chassis'], 'IO5': payload['head']})
        elif action in {'gimbal', 'gimbal_stop'}:
            if not gimbal:
                raise RuntimeError('Pan-tilt is not enabled in the rover hardware configuration')
            factory_command({'T': 135} if action == 'gimbal_stop' else
                            {'T': 133, 'X': payload['pan'], 'Y': payload['tilt'], 'SPD': 100, 'ACC': 10})
        else:
            raise RuntimeError('Unknown accessory operation')
        return {'message': 'Accessory request accepted by standard controller; physical state not confirmed'}
    if action in {'gimbal', 'gimbal_stop'}:
        raise RuntimeError('Pan-tilt is locked in ROS mode to preserve the mapping camera alignment. Use Standard control mode.')
    if action == 'accessory_status':
        return docker(ros_base + '''
end=time.monotonic()+1
while time.monotonic()<end: rclpy.spin_once(n,timeout_sec=.1)
names={name for name,types in n.get_service_names_and_types()}
lights=n.count_subscribers('/ugv/led_ctrl')>0 and '/sensor_guard/disarm' in names
print('ROVER_RESULT='+json.dumps({'mode':'ros','lights_available':lights,'gimbal_available':False,'gimbal_reason':'Locked during ROS mapping; use Standard control mode','camera_start_available':'/oak/start_camera' in names,'message':'ROS accessory interfaces checked'}))
''')
    if action == 'camera_start':
        return docker(ros_base + "call('/oak/start_camera',Trigger)\nprint('ROVER_RESULT='+json.dumps({'message':'Camera started; motors remain under the sensor guard'}))")
    if action == 'lights':
        values = json.dumps([payload['chassis'], payload['head']])
        return docker(ros_base + '''
from std_msgs.msg import Float32MultiArray
# A named guard service must be present; never start another serial driver.
c=n.create_client(Trigger,'/sensor_guard/disarm')
if not c.wait_for_service(timeout_sec=2): raise RuntimeError('Guarded chassis controller unavailable')
p=n.create_publisher(Float32MultiArray,'/ugv/led_ctrl',1)
end=time.monotonic()+2
while p.get_subscription_count()==0 and time.monotonic()<end: rclpy.spin_once(n,timeout_sec=.1)
if p.get_subscription_count()==0: raise RuntimeError('Light controller unavailable')
m=Float32MultiArray();m.data=[float(v) for v in ''' + values + '''];p.publish(m)
for _ in range(5): rclpy.spin_once(n,timeout_sec=.1)
print('ROVER_RESULT='+json.dumps({'message':'Light request sent to guarded controller; physical brightness not confirmed'}))
''')
    raise RuntimeError('Unknown accessory operation')
