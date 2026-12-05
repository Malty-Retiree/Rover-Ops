"""Install a consistent speed profile only while a fresh session is stopped."""
import hashlib
import json
import math
from pathlib import Path
from rover_speed import validate_speed

BUNDLED_SPEED_FILES = {}  # Replaced by build.sh with the reviewed application resources.
PREVIOUS_SPEED_HASHES = {
    'rover_sensor_guard.py': ('b617063b262d5127e775d46ab6ab447ea18d74ab0c5b486c2a38d8fada932a8f', '1bd139e68b46c1c31dd6c8dccc544678a054684e242b574fd7aa0f26f63f2bde', '4a49abaa2d7ca728b9a773d41277cc4388c7ad94a0ff508cac9232a95fcacf95'),
    'rover_mapping.launch.py': ('0c5891f7ab85e81cc46230cc02f2e20b2f17f262bdc065268c4c8f59c345efdc', 'd7afbc671a9f3fff8c280afb01ac35e2b1931bd2d94666875923c96b23044644', '136c67d8a820eae189bea26c78d6f32a60a03b95c858c0133149e8c9039be1dc'),
    'rover_manual.py': 'e55d38d32e9e0254a78feded3640149d686896ced8340c2c603975f12a702a64',
}


def configure_speed(root, value, session_launch=None, database=None, sources=None):
    speed = validate_speed(value)
    sources = BUNDLED_SPEED_FILES if sources is None else sources
    required = {'rover_sensor_guard.py', 'rover_mapping.launch.py', 'rover_speed.py', 'rover_manual.py', 'rover_manual_relay.py', 'rover_manual_connect.py','rover_preview.py','rover_navigation_feedback.py'}
    if set(sources) != required:
        raise RuntimeError('Speed configuration resources are incomplete')
    # Validate every file before replacing any. Preserve unexpected custom configurations.
    for name, source in sources.items():
        compile(source, name, 'exec')
        path = root / name
        if path.exists() and path.read_text() != source:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            approved = PREVIOUS_SPEED_HASHES.get(name, ())
            if digest not in (approved if isinstance(approved, tuple) else (approved,)):
                raise RuntimeError('Rover configuration has changed: ' + name + '. Existing files preserved.')
    launch_source = sources['rover_mapping.launch.py']
    assignment = "database = workspace / f'rtabmap-autonomous_{stamp}.db'"
    if session_launch is not None:
        if launch_source.count(assignment) != 1 or database is None:
            raise RuntimeError('Cannot configure the fresh session launcher')
        launch_source = launch_source.replace(assignment, 'database = workspace / ' + repr(database.name))
        compile(launch_source, 'session-launch', 'exec')
    for name, source in sources.items():
        path = root / name
        if path.exists() and path.read_text() == source:
            continue
        if path.exists():
            backup = path.with_name(name + '.before-speed-settings')
            if not backup.exists():
                backup.write_bytes(path.read_bytes())
        temporary = path.with_name(name + '.speed-partial')
        temporary.write_text(source)
        temporary.replace(path)
    profile = root / 'rover-ops-speed.json'
    temporary = profile.with_suffix('.partial')
    temporary.write_text(json.dumps({'forward_mps': speed}))
    temporary.replace(profile)
    if session_launch is not None:
        session_launch.write_text(launch_source)
    return speed


def verify_speed(docker, ros_base, expected):
    expected = validate_speed(expected)
    # Check both Nav2 components plus the actual motor-boundary guard telemetry.
    result = docker(ros_base + '''
from rcl_interfaces.srv import GetParameters
from rclpy.qos import QoSProfile,DurabilityPolicy
state={};received=[0.0]
def on_guard(m):
 state.update(json.loads(m.data));received[0]=time.monotonic()
sub=n.create_subscription(String,'/sensor_guard/status',on_guard,QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
end=time.monotonic()+5
while time.monotonic()<end:
 rclpy.spin_once(n,timeout_sec=.1)
 if state and time.monotonic()-received[0]<1: break
if state.get('mode')!='DISARMED': raise RuntimeError('Speed verification requires DISARMED')
limits=[state.get('forward_limit_mps')]
for service,names in [('/controller_server/get_parameters',['FollowPath.max_vel_x','FollowPath.max_speed_xy']),('/velocity_smoother/get_parameters',['max_velocity'])]:
 q=GetParameters.Request();q.names=names;r=call(service,GetParameters,q)
 for v in r.values:
  if v.type==3: limits.append(v.double_value)
  elif v.type==8 and v.double_array_value: limits.append(v.double_array_value[0])
  else: raise RuntimeError('Invalid speed parameter response')
print('ROVER_RESULT='+json.dumps({'speed_limits':limits,'guard':'DISARMED'}))
''')
    limits = result.get('speed_limits', [])
    if len(limits) != 4 or any(isinstance(v,bool) or not isinstance(v, (float, int)) or not math.isfinite(v) or abs(v-expected)>0.000001 for v in limits):
        raise RuntimeError('Speed limits did not agree; rover left disarmed. Check the session before Explore.')
    return {'active_speed_mps': expected, 'speed_verified': True}
