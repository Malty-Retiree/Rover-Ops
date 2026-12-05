#!/usr/bin/env python3
"""Fixed rover operations, sent over authenticated SSH; no resident service."""
import sys, os, json, time, signal, subprocess, sqlite3, fcntl, base64
from pathlib import Path
ROOT = Path('/home/ws/ugv_ws')
CONTAINER = 'ugv_rpi_ros_humble'
ACTION = sys.argv[1] if len(sys.argv) in (2,3) else ''
PAYLOAD = json.loads(base64.b64decode(sys.argv[2], validate=True)) if len(sys.argv)==3 else {}
ALLOWED = {'status', 'prepare', 'explore', 'stop', 'save', 'control', 'clear_hold', 'new_map', 'accessory_status', 'lights', 'gimbal', 'gimbal_stop', 'camera_start', 'capability_status', 'ggwave_send'}

def run(args, timeout=60, check=True):
    p = subprocess.run(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if check and p.returncode:
        raise RuntimeError((p.stderr or p.stdout)[-2000:])
    return p

def docker(code, timeout=60):
    p = subprocess.run(['sudo', '-n', 'docker', 'exec', '-i', CONTAINER, 'bash', '-lc',
        'source /opt/ros/humble/setup.bash; source /home/ws/ugv_ws/install/setup.bash; python3 -'],
        input=code, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout)[-2000:])
    for line in reversed(p.stdout.splitlines()):
        if line.startswith('ROVER_RESULT='):
            return json.loads(line[13:])
    raise RuntimeError('Rover did not return a result: ' + (p.stdout+p.stderr)[-1000:])

ROS_BASE = '''import rclpy,json,time,os,signal,sqlite3
from pathlib import Path
from std_srvs.srv import Trigger,Empty
from std_msgs.msg import Bool,String
rclpy.init()
n=rclpy.create_node('rover_ops_request')
def call(name,typ,request=None,timeout=15):
 c=n.create_client(typ,name)
 if not c.wait_for_service(timeout_sec=5): raise RuntimeError(name+' unavailable')
 f=c.call_async(request or typ.Request());rclpy.spin_until_future_complete(n,f,timeout_sec=timeout)
 if not f.done(): raise RuntimeError(name+' timed out')
 v=f.result()
 if hasattr(v,'success') and not v.success: raise RuntimeError(v.message)
 return v
'''
STOP = "call('/sensor_guard/disarm',Trigger)\n"

def ros_stop():
    return docker(ROS_BASE+STOP+"print('ROVER_RESULT='+json.dumps({'message':'Stopped. Sensor guard is latched DISARMED.'}))")

def snapshot():
    # Stop before saving. Save a consistent database snapshot, preserving the working database.
    return docker(ROS_BASE+STOP+'''call('/rtabmap/pause',Empty)
from rcl_interfaces.srv import GetParameters
q=GetParameters.Request();q.names=['database_path']
r=call('/rtabmap/get_parameters',GetParameters,q)
src=Path(r.values[0].string_value)
if not src.is_file(): raise RuntimeError('Mapping database not found')
out=src.with_name(src.stem+'_saved_'+time.strftime('%Y%m%d_%H%M%S')+'_'+__import__('uuid').uuid4().hex+'.db')
if __import__('shutil').disk_usage(src.parent).free < src.stat().st_size * 1.2: raise RuntimeError('Not enough free space for a verified snapshot')
partial=out.with_suffix('.partial')
a=sqlite3.connect('file:'+str(src)+'?mode=ro',uri=True);b=sqlite3.connect(str(partial))
try:
 a.backup(b);check=b.execute('pragma quick_check').fetchone()[0]
finally: b.close();a.close()
if check!='ok': raise RuntimeError('Database verification failed: '+check)
partial.replace(out)
# Capture the ground grid from the paused mapper, preserving map coordinates.
from nav_msgs.msg import OccupancyGrid
from rclpy.qos import QoSProfile,DurabilityPolicy
maps=[]
sub=n.create_subscription(OccupancyGrid,'/map',lambda m: maps.append(m),QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
end=time.monotonic()+10
while not maps and time.monotonic()<end: rclpy.spin_once(n,timeout_sec=.1)
ground=[]
if maps:
 import math
 m=maps[-1];w=m.info.width;h=m.info.height
 if w>0 and h>0 and len(m.data)==w*h:
  pgm=out.with_suffix('.pgm');yaml=out.with_suffix('.yaml')
  cells=bytes(205 if v<0 or 25<v<65 else 0 if v>=65 else 254 for y in range(h-1,-1,-1) for v in m.data[y*w:(y+1)*w])
  pgm.write_bytes(('P5\\n%d %d\\n255\\n'%(w,h)).encode()+cells)
  o=m.info.origin;q=o.orientation;yaw=math.atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))
  yaml.write_text('image: '+pgm.name+'\\nresolution: '+str(m.info.resolution)+'\\norigin: ['+str(o.position.x)+', '+str(o.position.y)+', '+str(yaw)+']\\nnegate: 0\\noccupied_thresh: 0.65\\nfree_thresh: 0.25\\n')
  ground=[str(pgm),str(yaml)]
result={'message':'Stopped and saved. Mapping remains paused.','database':str(out),'ground_files':ground,'bytes':out.stat().st_size,'integrity':check}
Path('/home/ws/ugv_ws/rover-ops-last-save.json').write_text(json.dumps(result))
print('ROVER_RESULT='+json.dumps(result))
''', timeout=600)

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

accessory_perform=perform
"""Read capability telemetry and enqueue audio through the existing local service."""
import json
import math
import socket
import time
from pathlib import Path


def capability_socket(request):
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.settimeout(5);client.connect('/run/rover-ggwave/control.sock')
            client.sendall(json.dumps(request).encode()+b'\n')
            raw=client.makefile('rb').readline(1_000_001)
        if len(raw)>1_000_000:raise RuntimeError('Audio response too large')
        result=json.loads(raw)
        if not isinstance(result,dict):raise RuntimeError('Incomplete audio response')
        if 'error' in result:raise RuntimeError(str(result['error']))
        return result
    except (OSError,ValueError) as error:
        raise RuntimeError('GGWave service unavailable: '+str(error)) from error


def capability_age(stamp,now):
    return max(0,now-stamp) if isinstance(stamp,(int,float)) and math.isfinite(stamp) and 946684800<=stamp<=now+5 else None


def capability_status():
    now=time.time();audio={'available':False,'state':'Unavailable'}
    try:
        audio=capability_socket({'action':'status'})
        audio.pop('events',None)
        age=capability_age(audio.get('capture_at'),now)
        audio['available']=audio.get('listening') is True and age is not None and age<3
        audio['last_rx_age']=capability_age(audio.get('last_rx_at'),now)
        audio['last_tx_age']=capability_age(audio.get('last_tx_at'),now)
    except RuntimeError as error:audio['error']=str(error)
    mesh={'connected':False}
    try:
        data=json.loads((Path.home()/'.local/state/rover-meshtastic/latest.json').read_text())
        heartbeat=capability_age(data.get('updated_at'),now)
        live=data.get('connected') is True and heartbeat is not None and heartbeat<20
        mesh['connected']=live
        records=list(data.get('metrics',{}).values())
        def own(kind):
            return next((r for r in records if r.get('kind')==kind and r.get('is_local') is True and r.get('node_id')==data.get('local_node_id')), {})
        def fresh(record):
            age=capability_age(record.get('source_time'),now)
            return live and age is not None and age<=120
        def copy(record,fields):
            if fresh(record):
                for source,target in fields.items():
                    value=record.get('values',{}).get(source)
                    if type(value) in (int,float) and math.isfinite(value):mesh[target]=value
        env=own('environmentMetrics');position=own('position');device=own('deviceMetrics')
        mesh['environment_age']=capability_age(env.get('source_time'),now)
        mesh['position_age']=capability_age(position.get('source_time'),now)
        copy(env,{'temperature':'temperature','relativeHumidity':'humidity','barometricPressure':'pressure'})
        copy(device,{'channelUtilization':'channel_utilization','airUtilTx':'transmit_airtime'})
        p=position.get('values',{})
        internal=p.get('locationSource') in ('LOC_INTERNAL',2) and data.get('node',{}).get('fixed_position') is False
        if internal:
            copy(position,{'satsInView':'satellites','pdop':'pdop','latitude':'latitude','longitude':'longitude'})
        mesh['position_fresh']=fresh(position) and internal and all(type(p.get(k)) in (int,float) and math.isfinite(p[k]) and abs(p[k])<=limit for k,limit in [('latitude',90),('longitude',180)])
        if not mesh['position_fresh']:
            mesh.pop('latitude',None);mesh.pop('longitude',None)
    except (OSError,ValueError,TypeError,AttributeError):pass
    return {'audio':audio,'mesh':mesh,'checked_at':now}


def capability_perform(action,payload):
    if not isinstance(payload,dict):raise ValueError('Invalid capability request')
    if action=='capability_status':
        if payload:raise ValueError('Unexpected status parameters')
        return capability_status()
    if action!='ggwave_send':raise ValueError('Unknown capability operation')
    if set(payload)!={'text','mode'}:raise ValueError('Unexpected send parameters')
    text=payload['text'];mode=payload['mode']
    if not isinstance(text,str) or not text.strip():raise ValueError('Enter a message')
    if len(text.encode('utf-8'))>120:raise ValueError('Message must be at most 120 UTF-8 bytes')
    if mode not in ('normal','fast','fastest'):raise ValueError('Invalid GGWave mode')
    result=capability_socket({'action':'send','text':text,'mode':mode})
    if result.get('queued') is not True or not isinstance(result.get('message_id'),str):
        raise RuntimeError('Send result unconfirmed. Check message history before retrying.')
    return {**result,'message':'Message queued for audio transmission'}

"""Save-first map rotation. Called only by the operator's Start New Map action."""
import json
import shutil
import sqlite3
import time
import uuid
from pathlib import Path


def create_session(root):
    required = ['rover_mapping.launch.py', 'rover_bringup.launch.py', 'rover_sensor_guard.py', 'rover_oak.yaml', 'rover_fastdds.xml']
    for name in required:
        if not (root / name).is_file():
            raise RuntimeError('Missing commissioned configuration: ' + name)
    if (root / 'rover_charging.lock').exists():
        raise RuntimeError('Charging hold active. Confirm supply disconnected and lead clear first.')
    source = (root / 'rover_mapping.launch.py').read_text()
    assignment = "database = workspace / f'rtabmap-autonomous_{stamp}.db'"
    if source.count(assignment) != 1:
        raise RuntimeError('The commissioned mapping launcher has changed. Previous map left intact; launcher needs review.')
    token = time.strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex
    database = root / ('rtabmap-ops_' + token + '.db')
    if database.exists():
        raise RuntimeError('Fresh database path already exists; no map overwritten')
    # Keep every commissioned setting; replace only the database path in a session copy.
    source = source.replace(assignment, 'database = workspace / ' + repr(database.name))
    compile(source, 'rover_ops_session.launch.py', 'exec')
    launch = root / ('rover_ops_session_' + token + '.launch.py')
    with launch.open('x') as output:
        output.write(source)
    return database, launch


def mapper_running(run, container):
    state = run(['sudo', '-n', 'docker', 'inspect', '--format', '{{.State.Running}}', container], check=False)
    if state.returncode != 0 or state.stdout.strip() not in {'true', 'false'}:
        raise RuntimeError('Cannot establish the mapping container state; previous map left intact')
    if state.stdout.strip() == 'false':
        return False
    process = run(['sudo', '-n', 'docker', 'exec', container, 'pgrep', '-f', '/rtabmap_slam/rtabmap'], check=False)
    if process.returncode not in (0, 1):
        raise RuntimeError('Cannot establish mapper state; previous map left intact')
    return process.returncode == 0


def save_stopped_database(root):
    candidates = [p for p in root.glob('rtabmap*.db') if '_saved_' not in p.name and p.is_file()]
    if not candidates:
        return {}
    source = max(candidates, key=lambda p: p.stat().st_mtime_ns)
    output = source.with_name(source.stem + '_saved_' + time.strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex + '.db')
    if shutil.disk_usage(root).free < source.stat().st_size * 1.2:
        raise RuntimeError('Not enough free space to preserve the previous map')
    partial = output.with_suffix('.partial')
    a = sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)
    b = sqlite3.connect(str(partial))
    try:
        a.backup(b)
        check = b.execute('pragma quick_check').fetchone()[0]
    finally:
        b.close()
        a.close()
    if check != 'ok':
        raise RuntimeError('Previous map verification failed: ' + check)
    partial.replace(output)
    result = {'database': str(output), 'ground_files': [], 'bytes': output.stat().st_size,
              'integrity': check, 'message': 'Previous stopped database saved and verified'}
    marker = root / 'rover-ops-last-save.json'
    temporary = marker.with_suffix('.partial')
    temporary.write_text(json.dumps(result))
    temporary.replace(marker)
    return result


def close_mapper(run, docker, ros_base, container):
    # Do not stop the container unless RTAB-Map has closed its working database.
    docker(ros_base + '''for p in Path('/proc').iterdir():
 if not p.name.isdigit(): continue
 try:
  args=(p/'cmdline').read_bytes().split(b'\\0')
  if args and args[0].endswith(b'/rtabmap_slam/rtabmap'): os.kill(int(p.name),signal.SIGINT)
 except (OSError,ValueError): pass
print('ROVER_RESULT='+json.dumps({'message':'Mapper closing'}))
''')
    for _ in range(60):
        process = run(['sudo', '-n', 'docker', 'exec', container, 'pgrep', '-f', '/rtabmap_slam/rtabmap'], check=False)
        if process.returncode == 1:
            return
        if process.returncode != 0:
            raise RuntimeError('Cannot verify mapper shutdown; fresh session not started')
        time.sleep(1)
    raise RuntimeError('Mapper has not exited; fresh session not started')


def verify_session(database, docker, ros_base):
    expected = json.dumps(str(database))
    return docker(ros_base + '''
from rcl_interfaces.srv import GetParameters
from rclpy.qos import QoSProfile,DurabilityPolicy
state={}
sub=n.create_subscription(String,'/sensor_guard/status',lambda m:state.update(json.loads(m.data)),QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
c=n.create_client(GetParameters,'/rtabmap/get_parameters')
if not c.wait_for_service(timeout_sec=60): raise RuntimeError('New mapper is not ready yet')
request=GetParameters.Request();request.names=['database_path']
f=c.call_async(request);rclpy.spin_until_future_complete(n,f,timeout_sec=15)
if not f.done() or f.result() is None: raise RuntimeError('Cannot verify new database path')
actual=f.result().values[0].string_value
if actual != ''' + expected + ''': raise RuntimeError('Mapper database does not match the requested fresh session')
end=time.monotonic()+15
while time.monotonic()<end:
 rclpy.spin_once(n,timeout_sec=.1)
 if state.get('mode')=='DISARMED' and Path(actual).is_file(): break
else: raise RuntimeError('New session has not confirmed DISARMED and a new database')
print('ROVER_RESULT='+json.dumps({'new_database':actual,'new_map_ready':True,'guard':'DISARMED'}))
''', timeout=100)


def start_new_map(root, container, run, docker, ros_base, snapshot, start_mapping, stop_factory=None, configure=None):
    saved = {}
    try:
        active = mapper_running(run, container)
        if active:
            docker(ros_base + "call('/sensor_guard/disarm',Trigger)\nprint('ROVER_RESULT='+json.dumps({'message':'Stopped for new map preparation'}))")
        if not active and stop_factory is not None:
            stop_factory()
        database, launch = create_session(root)
        # Snapshot disarms and pauses before copying when the mapper is alive.
        saved = snapshot() if active else save_stopped_database(root)
        if saved and (saved.get('integrity') != 'ok' or not Path(saved.get('database', '')).is_file()):
            raise RuntimeError('Previous map save is not verified; fresh session not started')
        if active and not saved:
            raise RuntimeError('No verified snapshot returned; fresh session not started')
        if active:
            close_mapper(run, docker, ros_base, container)
        # Remove the old ROS graph, including explorer, costmaps and retained map.
        state = run(['sudo', '-n', 'docker', 'inspect', '--format', '{{.State.Running}}', container], check=False)
        if state.returncode != 0 or state.stdout.strip() not in {'true', 'false'}:
            raise RuntimeError('Cannot verify container state before fresh launch')
        if state.stdout.strip() == 'true':
            run(['sudo', '-n', 'docker', 'stop', '-t', '30', container], timeout=45)
        if configure is not None:
            configure(launch, database)
        # start_mapping rechecks charging hold/configuration and never arms motors.
        start_mapping(launch)
        verified = verify_session(database, docker, ros_base)
        if verified.get('new_map_ready') is not True or verified.get('guard') != 'DISARMED' or verified.get('new_database') != str(database):
            raise RuntimeError('Fresh session did not return a verified database and DISARMED state')
        result = {**saved, **verified, 'message': 'Fresh map started; motors DISARMED. ' +
                  ('Previous map saved and verified. ' if saved else 'No previous mapping database was found. ') +
                  'Wait for healthy sensors, then choose Explore.'}
        return result
    except Exception as error:
        location = ' Previous verified map: ' + saved['database'] if saved.get('integrity') == 'ok' else ''
        raise RuntimeError('Start New Map did not complete: ' + str(error) + location +
                           ' No exploration was requested. Check rover status before retrying.') from error

"""Install a consistent speed profile only while a fresh session is stopped."""
import hashlib
import json
import math
from pathlib import Path
"""Shared, validated next-session forward speed for navigation and motor guard."""
import json
import math
from pathlib import Path

MIN_SPEED = 0.10
MAX_SPEED = 1.30  # Waveshare UGV Rover published chassis maximum, not an autonomy guarantee.
DEFAULT_SPEED = 0.25


def validate_speed(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise ValueError('Forward speed must be a number in m/s')
    speed = float(value)
    if not math.isfinite(speed) or not MIN_SPEED <= speed <= MAX_SPEED:
        raise ValueError('Forward speed must be between 0.10 and 1.30 m/s')
    return speed


def load_profile(root=Path('/home/ws/ugv_ws')):
    path = root / 'rover-ops-speed.json'
    if not path.exists():
        return DEFAULT_SPEED
    # Invalid profiles fail startup instead of silently raising the speed.
    return validate_speed(json.loads(path.read_text())['forward_mps'])


BUNDLED_SPEED_FILES = {'rover_speed.py': '"""Shared, validated next-session forward speed for navigation and motor guard."""\nimport json\nimport math\nfrom pathlib import Path\n\nMIN_SPEED = 0.10\nMAX_SPEED = 1.30  # Waveshare UGV Rover published chassis maximum, not an autonomy guarantee.\nDEFAULT_SPEED = 0.25\n\n\ndef validate_speed(value):\n    if isinstance(value, bool) or not isinstance(value, (float, int)):\n        raise ValueError(\'Forward speed must be a number in m/s\')\n    speed = float(value)\n    if not math.isfinite(speed) or not MIN_SPEED <= speed <= MAX_SPEED:\n        raise ValueError(\'Forward speed must be between 0.10 and 1.30 m/s\')\n    return speed\n\n\ndef load_profile(root=Path(\'/home/ws/ugv_ws\')):\n    path = root / \'rover-ops-speed.json\'\n    if not path.exists():\n        return DEFAULT_SPEED\n    # Invalid profiles fail startup instead of silently raising the speed.\n    return validate_speed(json.loads(path.read_text())[\'forward_mps\'])\n', 'rover_sensor_guard.py': '#!/usr/bin/env python3\n"""Latched sensor interlock at the rover\'s serial motor-command boundary.\n\nProduction starts DISARMED. A charging hold blocks arming. No automatic resume.\n--test-transport uses a fake serial port and requires an isolated ROS namespace.\n"""\nimport json\nimport math\nimport os\nimport sys\nimport time\nfrom pathlib import Path\nfrom rover_speed import load_profile, validate_speed\n\nLIMITS = {\'scan\': 2.5, \'camera\': 3.0, \'odom\': 2.0, \'mapping\': 6.0}\n\n\nclass Gate:\n    def __init__(self, stable_seconds=10.0, forward_limit=0.25):\n        self.forward_limit = validate_speed(forward_limit)\n        self.mode = \'DISARMED\'\n        self.reason = \'Operator arm required\'\n        self.seen = {}\n        self.healthy_since = None\n        self.stable_seconds = stable_seconds\n\n    def observe(self, name, now, stamp_age):\n        self.seen[name] = (now, stamp_age)\n\n    def bad_sources(self, now):\n        bad = []\n        for name, limit in LIMITS.items():\n            sample = self.seen.get(name)\n            if sample is None:\n                bad.append(name + \': missing\')\n                continue\n            received, initial_age = sample\n            age = now - received\n            source_age = initial_age + age\n            if not math.isfinite(initial_age) or initial_age < -1 or age > limit or source_age > limit:\n                bad.append(name + \': stale/invalid frame\')\n        return bad\n\n    def tick(self, now, charging=False):\n        bad = self.bad_sources(now)\n        if bad or charging:\n            self.healthy_since = None\n        elif self.healthy_since is None:\n            self.healthy_since = now\n        if self.mode == \'ARMED\' and (bad or charging):\n            self.mode = \'FAULT\'\n            self.reason = \'Charging hold\' if charging else \'; \'.join(bad)\n        return self.mode\n\n    def arm(self, now, charging=False):\n        self.tick(now, charging)\n        if charging:\n            return False, \'Charging hold: disconnect lead and explicitly clear operator hold first\'\n        bad = self.bad_sources(now)\n        if bad:\n            return False, \'; \'.join(bad)\n        if self.healthy_since is None or now - self.healthy_since < self.stable_seconds:\n            return False, f\'Need {self.stable_seconds:g}s continuously healthy sensors\'\n        self.mode, self.reason = \'ARMED\', \'Operator armed\'\n        return True, self.reason\n\n    def disarm(self):\n        self.mode, self.reason = \'DISARMED\', \'Operator disarmed\'\n\n    def command(self, x, z, now, charging=False):\n        self.tick(now, charging)\n        if self.mode != \'ARMED\':\n            return 0.0, 0.0\n        if not math.isfinite(x) or not math.isfinite(z):\n            self.mode, self.reason = \'FAULT\', \'Non-finite velocity command\'\n            return 0.0, 0.0\n        # Preserve the vendor driver\'s angular minimum, with explicit ceilings.\n        x, z = max(-0.10, min(self.forward_limit, x)), max(-0.35, min(0.35, z))\n        if x == 0 and 0 < abs(z) < 0.2:\n            z = math.copysign(0.2, z)\n        return x, z\n\n\ndef main():\n    test_mode = \'--test-transport\' in sys.argv\n    if test_mode:\n        sys.argv.remove(\'--test-transport\')\n    import rclpy\n    from rclpy.qos import qos_profile_sensor_data, QoSProfile, DurabilityPolicy\n    from geometry_msgs.msg import Twist\n    from sensor_msgs.msg import LaserScan, CameraInfo\n    from nav_msgs.msg import Odometry\n    from rtabmap_msgs.msg import Info\n    from action_msgs.msg import GoalStatusArray\n    from action_msgs.srv import CancelGoal\n    from std_msgs.msg import Bool, String\n    from std_srvs.srv import Trigger\n    if test_mode:\n        import serial\n        class FakeSerial:\n            def __init__(self, *args, **kwargs):\n                self.write_timeout = 0.1\n            def write(self, data):\n                return len(data)\n            def close(self):\n                pass\n        serial.Serial = FakeSerial\n    # Import only here: the vendor module opens /dev/ttyAMA0 at import time.\n    from ugv_bringup.ugv_driver import UgvDriver, ser\n    ser.write_timeout = 0.1\n    rclpy.init()\n\n    class GuardedDriver(UgvDriver):\n        def __init__(self):\n            self.gate = Gate(stable_seconds=0.5 if test_mode else 10.0,\n                             forward_limit=0.25 if test_mode else load_profile())\n            self.last_command = None\n            self.last_effects = 0.0\n            self.goal_active = False\n            self.cancel_pending = None\n            self.low_voltage = False\n            self.last_output = (0.0, 0.0)\n            super().__init__(\'ugv_driver\')\n            self.destroy_subscription(self.cmd_vel_sub_)\n            self.cmd_vel_sub_ = self.create_subscription(Twist, \'cmd_vel\', self.cmd_vel_callback, 1)\n            if test_mode and not self.get_namespace().startswith(\'/rover_guard_test\'):\n                raise RuntimeError(\'Fake transport requires /rover_guard_test namespace\')\n            self.hold_path = Path(\'/tmp/rover_guard_test.charging\' if test_mode else\n                                  \'/home/ws/ugv_ws/rover_charging.lock\')\n            qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)\n            self.status_pub = self.create_publisher(String, \'sensor_guard/status\', qos)\n            self.output_pub = self.create_publisher(Twist, \'sensor_guard/output\', 10)\n            self.pause_pub = self.create_publisher(Bool, \'explore/resume\', 10)\n            self.cancel = self.create_client(CancelGoal, \'navigate_to_pose/_action/cancel_goal\')\n            self.source_subs = []\n            for key, topic, typ in [(\'scan\',\'scan\',LaserScan), (\'camera\',\'oak/rgb/camera_info\',CameraInfo),\n                                    (\'odom\',\'odom\',Odometry), (\'mapping\',\'info\',Info)]:\n                self.source_subs.append(self.create_subscription(\n                    typ, topic, lambda msg,k=key:self.heartbeat(k,msg), qos_profile_sensor_data))\n            self.goal_sub = self.create_subscription(GoalStatusArray, \'navigate_to_pose/_action/status\',\n                self.goals, QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL))\n            self.arm_srv = self.create_service(Trigger, \'sensor_guard/arm\', self.arm)\n            self.disarm_srv = self.create_service(Trigger, \'sensor_guard/disarm\', self.disarm)\n            self.control_timer = self.create_timer(0.05, self.control)\n            self.status_timer = self.create_timer(0.5, self.status)\n            self.send_zero()\n\n        def heartbeat(self, key, msg):\n            stamp = msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9\n            ros_now = self.get_clock().now().nanoseconds / 1e9\n            valid=True\n            if key==\'scan\':\n                valid=len(msg.ranges)>=10 and msg.angle_increment>0 and msg.range_max>msg.range_min>=0 and any(not math.isnan(v) for v in msg.ranges)\n            elif key==\'camera\':\n                valid=msg.width>0 and msg.height>0 and msg.k[0]>0 and msg.k[4]>0\n            elif key==\'odom\':\n                p=msg.pose.pose.position;q=msg.pose.pose.orientation\n                valid=all(math.isfinite(v) for v in [p.x,p.y,p.z,q.x,q.y,q.z,q.w,msg.twist.twist.linear.x,msg.twist.twist.angular.z]) and abs(q.x*q.x+q.y*q.y+q.z*q.z+q.w*q.w-1)<0.1\n            elif key==\'mapping\':\n                valid=msg.ref_id>0\n            self.gate.observe(key, time.monotonic(), ros_now-stamp if valid else math.nan)\n\n        def goals(self, msg):\n            self.goal_active = any(g.status in (1,2,3) for g in msg.status_list)\n\n        def send(self, x, z):\n            msg = Twist();msg.linear.x = float(x);msg.angular.z = float(z)\n            try:\n                UgvDriver.cmd_vel_callback(self, msg)\n                self.last_output = (x, z)\n                if rclpy.ok():self.output_pub.publish(msg)\n            except Exception as e:\n                self.gate.mode, self.gate.reason = \'FAULT\', \'Serial write failed: \' + str(e)\n                self.get_logger().error(self.gate.reason)\n\n        def send_zero(self):\n            self.send(0.0, 0.0)\n\n        def cmd_vel_callback(self, msg):\n            now = time.monotonic();self.last_command = now\n            self.send(*self.gate.command(msg.linear.x, msg.angular.z, now, self.hold_path.exists()))\n\n        def voltage_callback(self, msg):\n            # Avoid the vendor\'s blocking audio/sleep callback inside the safety executor.\n            self.low_voltage = 0.1 < msg.data < 9.0\n            if self.low_voltage:\n                self.gate.mode, self.gate.reason = \'FAULT\', \'Base voltage below 9 V\'\n                self.send_zero()\n\n        def arm(self, request, response):\n            if self.low_voltage:\n                response.success=False;response.message=\'Base voltage below 9 V\';return response\n            response.success, response.message = self.gate.arm(time.monotonic(), self.hold_path.exists())\n            self.status();return response\n\n        def disarm(self, request, response):\n            self.gate.disarm();self.last_effects=0;self.send_zero();self.stop_effects()\n            response.success=True;response.message=\'Disarmed; explicit arm required\'\n            self.status();return response\n\n        def stop_effects(self):\n            self.pause_pub.publish(Bool(data=False))\n            if self.cancel.service_is_ready() and (self.cancel_pending is None or self.cancel_pending.done()):\n                self.cancel_pending=self.cancel.call_async(CancelGoal.Request())\n\n        def control(self):\n            now = time.monotonic();before = self.gate.mode\n            self.gate.tick(now, self.hold_path.exists())\n            if self.gate.mode != \'ARMED\':\n                self.send_zero()\n                if now-self.last_effects>=1.0:\n                    self.stop_effects();self.last_effects=now\n            elif self.last_command is None or now-self.last_command>0.4:\n                self.send_zero()  # Upstream command-stream timeout, even with healthy sensors.\n            if self.gate.mode != before:\n                self.get_logger().error(\'INTERLOCK \'+self.gate.mode+\': \'+self.gate.reason)\n                self.status()\n\n        def status(self):\n            now=time.monotonic()\n            d={\'mode\':self.gate.mode,\'reason\':self.gate.reason,\'charging_hold\':self.hold_path.exists(),\n               \'forward_limit_mps\':self.gate.forward_limit,\n               \'test_transport\':test_mode,\'bad_sources\':self.gate.bad_sources(now),\n               \'receive_age\':{k:round(now-v[0],3) for k,v in self.gate.seen.items()},\n               \'last_output\':self.last_output,\'command_timeout\':self.last_command is None or now-self.last_command>0.4}\n            self.status_pub.publish(String(data=json.dumps(d)))\n\n    driver = None\n    try:\n        driver = GuardedDriver()\n        rclpy.spin(driver)\n    except KeyboardInterrupt:\n        pass\n    finally:\n        if driver is not None:\n            driver.send_zero();driver.destroy_node()\n        ser.close()\n        if rclpy.ok():rclpy.shutdown()\n\n\nif __name__ == \'__main__\':\n    main()\n', 'rover_mapping.launch.py': '"""RTAB-Map + Nav2 + Vizanti for the Waveshare Pi rover.\n\nLaunch stationary by default. Start explore_lite separately after checking\nthe browser map. Vendor files are read, never changed.\n"""\nfrom datetime import datetime\nfrom pathlib import Path\nimport yaml\n\nfrom ament_index_python.packages import get_package_share_directory\nfrom launch import LaunchDescription\nfrom launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, LogInfo, GroupAction, SetEnvironmentVariable\nfrom launch.launch_description_sources import PythonLaunchDescriptionSource\nfrom launch_ros.actions import Node\n\n\ndef include(package, relative, **arguments):\n    return IncludeLaunchDescription(\n        PythonLaunchDescriptionSource(\n            str(Path(get_package_share_directory(package)) / relative)\n        ),\n        launch_arguments=arguments.items(),\n    )\n\n\ndef generate_launch_description():\n    workspace = Path(\'/home/ws/ugv_ws\')\n    import sys\n    if str(workspace) not in sys.path: sys.path.insert(0, str(workspace))\n    from rover_speed import load_profile\n    forward_speed = load_profile(workspace)\n    stamp = datetime.now().strftime(\'%Y%m%d_%H%M%S\')\n    database = workspace / f\'rtabmap-autonomous_{stamp}.db\'\n    config_path = workspace / \'rover_navigation.yaml\'\n    vendor_config = Path(get_package_share_directory(\'ugv_nav\')) / \'param/slam_nav.yaml\'\n    config = yaml.safe_load(vendor_config.read_text())\n\n    controller = config[\'controller_server\'][\'ros__parameters\']\n    controller.pop(\'ontroller_frequency\', None)\n    controller[\'controller_frequency\'] = 10.0\n    controller.pop(\'goal_checker_plugin\', None)\n    controller[\'goal_checker_plugins\'] = [\'goal_checker\']\n    controller[\'progress_checker\'].update(\n        required_movement_radius=0.2, movement_time_allowance=30.0\n    )\n    controller[\'FollowPath\'].update(\n        max_vel_x=forward_speed, max_speed_xy=forward_speed, max_vel_theta=0.35,\n        rotate_to_heading_angular_vel=0.35, max_angular_accel=0.5,\n        acc_lim_x=0.3, decel_lim_x=-0.3,\n        acc_lim_theta=0.5, decel_lim_theta=-0.5,\n        trans_stopped_velocity=0.02, debug_trajectory_details=False,\n    )\n    for name in (\'local_costmap\', \'global_costmap\'):\n        costmap = config[name][name][\'ros__parameters\']\n        costmap[\'robot_base_frame\'] = \'base_footprint\'\n        # Conservative circular clearance around the standard 253 x 231 mm rover.\n        costmap[\'robot_radius\'] = 0.20\n        costmap.pop(\'footprint\', None)\n        costmap[\'static_layer\'][\'map_topic\'] = \'/map\'\n        costmap[\'inflation_layer\'][\'inflation_radius\'] = 0.30\n    config[\'velocity_smoother\'][\'ros__parameters\'].update(\n        max_velocity=[forward_speed, 0.0, 0.35],\n        min_velocity=[-0.10, 0.0, -0.35],\n        max_accel=[0.3, 0.0, 0.5],\n        max_decel=[-0.3, 0.0, -0.5],\n        velocity_timeout=0.5,\n    )\n    config[\'behavior_server\'][\'ros__parameters\'].update(\n        max_rotational_vel=0.35, min_rotational_vel=0.10,\n        rotational_acc_lim=0.5,\n    )\n    config_path.write_text(yaml.safe_dump(config, sort_keys=False))\n\n    mapping = Node(\n        package=\'rtabmap_slam\', executable=\'rtabmap\', name=\'rtabmap\',\n        output=\'screen\', sigterm_timeout=\'30\', sigkill_timeout=\'30\',\n        parameters=[{\n            \'use_sim_time\': False,\n            \'frame_id\': \'base_footprint\', \'map_frame_id\': \'map\',\n            \'database_path\': str(database),\n            \'subscribe_rgb\': True, \'subscribe_depth\': True,\n            \'subscribe_scan\': True, \'subscribe_odom_info\': False,\n            \'approx_sync\': True, \'sync_queue_size\': 30,\n            \'topic_queue_size\': 10,\n            \'qos_image\': 2, \'qos_camera_info\': 2,\n            \'qos_scan\': 2, \'qos_odom\': 2,\n            \'Rtabmap/DetectionRate\': \'2.0\',\n            \'Reg/Force3DoF\': \'true\',\n            \'Grid/Sensor\': \'0\', \'Grid/RangeMax\': \'8.0\',\n            \'Mem/IncrementalMemory\': \'true\',\n            \'DbSqlite3/InMemory\': \'false\',\n            \'DbSqlite3/Synchronous\': \'2\',\n        }],\n        remappings=[\n            (\'odom\', \'/odom\'), (\'scan\', \'/scan\'),\n            (\'rgb/image\', \'/oak/rgb/image_rect\'),\n            (\'rgb/camera_info\', \'/oak/rgb/camera_info\'),\n            (\'depth/image\', \'/oak/stereo/image_raw\'),\n            (\'map\', \'/map\'), (\'grid_map\', \'/map\'),\n        ],\n    )\n    return LaunchDescription([\n        DeclareLaunchArgument(\'use_rviz\', default_value=\'false\'),\n        LogInfo(msg=f\'Database for this run: {database}\'),\n        LogInfo(msg=\'Browser map: http://100.118.151.26:5100 ; websocket port 5001\'),\n        LogInfo(msg=\'Exploration is NOT started. No navigation goals are sent by this launcher.\'),\n        IncludeLaunchDescription(PythonLaunchDescriptionSource(str(workspace / \'rover_bringup.launch.py\')),\n            launch_arguments={\'use_rviz\':\'false\'}.items()),\n        GroupAction([\n            SetEnvironmentVariable(\'FASTRTPS_DEFAULT_PROFILES_FILE\', str(workspace / \'rover_fastdds.xml\')),\n            include(\'ugv_vision\', \'launch/oak_d_lite.launch.py\', params_file=str(workspace / \'rover_oak.yaml\')),\n        ]),\n        mapping,\n        include(\'nav2_bringup\', \'launch/navigation_launch.py\',\n                use_sim_time=\'False\', autostart=\'True\',\n                use_composition=\'False\', use_respawn=\'False\',\n                params_file=str(config_path)),\n        include(\'vizanti_server\', \'launch/vizanti_server.launch.py\',\n                host=\'0.0.0.0\', port=\'5100\', port_rosbridge=\'5001\',\n                flask_debug=\'false\'),\n    ])\n'}  # Replaced by build.sh with the reviewed application resources.
PREVIOUS_SPEED_HASHES = {
    'rover_sensor_guard.py': 'b617063b262d5127e775d46ab6ab447ea18d74ab0c5b486c2a38d8fada932a8f',
    'rover_mapping.launch.py': '0c5891f7ab85e81cc46230cc02f2e20b2f17f262bdc065268c4c8f59c345efdc',
}


def configure_speed(root, value, session_launch=None, database=None, sources=None):
    speed = validate_speed(value)
    sources = BUNDLED_SPEED_FILES if sources is None else sources
    required = {'rover_sensor_guard.py', 'rover_mapping.launch.py', 'rover_speed.py'}
    if set(sources) != required:
        raise RuntimeError('Speed configuration resources are incomplete')
    # Validate every file before replacing any. Preserve unexpected custom configurations.
    for name, source in sources.items():
        compile(source, name, 'exec')
        path = root / name
        if path.exists() and path.read_text() != source:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != PREVIOUS_SPEED_HASHES.get(name):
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


def stop_factory_app():
    process = run(['pgrep','-f','^/home/ws/ugv_rpi/ugv-env/bin/python /home/ws/ugv_rpi/app[.]py$'],check=False)
    if process.returncode == 1: return
    if process.returncode != 0: raise RuntimeError('Cannot establish standard controller state')
    pids = [int(value) for value in process.stdout.split()]
    if not pids: raise RuntimeError('Standard controller process lookup was incomplete')
    # Stop through its existing serial owner before ending the factory process.
    import urllib.request, urllib.parse
    body = urllib.parse.urlencode({'command':'base -c {"T":1,"L":0,"R":0}'}).encode()
    request = urllib.request.Request('http://127.0.0.1:5000/send_command',data=body)
    with urllib.request.urlopen(request,timeout=5) as response:
        if json.load(response).get('status') != 'success':
            raise RuntimeError('Standard controller did not accept Stop; mapping not started')
    for pid in pids:
        try: os.kill(pid,signal.SIGTERM)
        except ProcessLookupError: continue
        time.sleep(2)
        try: os.kill(pid,0)
        except ProcessLookupError: continue
        os.kill(pid,signal.SIGKILL)

def start_mapping(launch_path=None):
    launch_path = launch_path or ROOT/'rover_mapping.launch.py'
    required=['rover_mapping.launch.py','rover_bringup.launch.py','rover_sensor_guard.py','rover_oak.yaml','rover_fastdds.xml']
    for f in required:
        if not (ROOT/f).is_file(): raise RuntimeError('Missing commissioned configuration: '+f)
    # The operator confirms the lead is clear in the app. Remove only the manual charging hold.
    if (ROOT/'rover_charging.lock').exists(): raise RuntimeError('Charging hold active. Confirm supply disconnected in the app first.')
    stop_factory_app()
    run(['sudo','-n','docker','start',CONTAINER])
    run(['sudo','-n','docker','exec','-d',CONTAINER,'bash','-lc',
         'source /opt/ros/humble/setup.bash; source /home/ws/ugv_ws/install/setup.bash; '
         'export UGV_MODEL=ugv_rover LDLIDAR_MODEL=ld19; '
         'exec ros2 launch '+str(launch_path)+' use_rviz:=false '
         '>> /home/ws/ugv_ws/rover-ops-mapping.log 2>&1'])
    # Explorer waits for the map; immediately pause it. Guard starts disarmed regardless.
    run(['sudo','-n','docker','exec','-d',CONTAINER,'bash','-lc',
         'source /opt/ros/humble/setup.bash; source /home/ws/ugv_ws/install/setup.bash; '
         'exec ros2 run explore_lite explore --ros-args '
         '--params-file /home/ws/ugv_ws/install/explore_lite/share/explore_lite/config/params.yaml '
         '-p use_sim_time:=false -p min_frontier_size:=0.3 -p return_to_init:=false '
         '>> /home/ws/ugv_ws/rover-ops-explore.log 2>&1'])
    return {'message':'Mapping starting, stationary. Wait for fresh sensors, then choose Explore.'}

def main():
    if ACTION not in ALLOWED: raise RuntimeError('Unknown operation')
    if ACTION in {'stop','status','accessory_status','gimbal_stop','capability_status','ggwave_send'}: return operation()
    with open('/tmp/rover-ops-operation.lock', 'a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise RuntimeError('Another rover operation is still running.')
        return operation()

def operation():
    if ACTION in {'capability_status','ggwave_send'}:
        return capability_perform(ACTION, PAYLOAD)
    if ACTION in {'accessory_status','lights','gimbal','gimbal_stop','camera_start'}:
        return accessory_perform(ACTION, PAYLOAD, run, docker, ROS_BASE)
    if ACTION == 'clear_hold':
        (ROOT/'rover_charging.lock').unlink(missing_ok=True)
        return {'message':'Charging hold cleared by operator. Wait for 10 seconds of fresh sensors before Explore.'}
    if ACTION == 'status':
        saved={}
        try:
            saved=json.loads((ROOT/'rover-ops-last-save.json').read_text())
            if saved.get('integrity')!='ok' or not Path(saved.get('database','')).is_file(): saved={}
        except (OSError,ValueError): pass
        return {**saved,'message':'Authenticated rover connection ready', 'disk_free':__import__('shutil').disk_usage('/home/ws').free,
                'docker':run(['sudo','-n','docker','inspect','--format','{{.State.Running}}',CONTAINER],check=False).stdout.strip(),
                'stock_running':bool(run(['pgrep','-f','^/home/ws/ugv_rpi/ugv-env/bin/python /home/ws/ugv_rpi/app[.]py$'],check=False).stdout.strip())}
    if ACTION == 'stop': return ros_stop()
    if ACTION == 'save': return snapshot()
    if ACTION == 'explore':
        if (ROOT/'rover-ops-speed.json').exists():
            ros_stop()
            verify_speed(docker, ROS_BASE, load_profile(ROOT))
        return docker(ROS_BASE+'''# Verify navigation and exploration are available before arming.
from lifecycle_msgs.srv import GetState
for service in ['/controller_server/get_state','/planner_server/get_state','/bt_navigator/get_state']:
 if call(service,GetState).current_state.id != 3: raise RuntimeError(service+' is not active')
if 'explore_node' not in n.get_node_names(): raise RuntimeError('Explorer is not running. Prepare mapping first.')
# A power-saving camera stop must be reversible from the app itself.
from rclpy.qos import QoSProfile,DurabilityPolicy
state={}
sub=n.create_subscription(String,'/sensor_guard/status',lambda m:state.update(json.loads(m.data)),QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
end=time.monotonic()+2
while time.monotonic()<end: rclpy.spin_once(n,timeout_sec=.05)
if not state: raise RuntimeError('Sensor guard status unavailable')
if state.get('charging_hold'): raise RuntimeError('Charging hold is active; disconnect power and explicitly clear the hold first')
if state.get('receive_age',{}).get('camera',999)>3:
 call('/oak/start_camera',Trigger)
# Resume calculations, then wait for actual mapping health before motor arm.
call('/rtabmap/resume',Empty)
end=time.monotonic()+35;healthy_since=None
while time.monotonic()<end:
 rclpy.spin_once(n,timeout_sec=.1)
 if state.get('charging_hold'): raise RuntimeError('Charging hold was set during readiness checks')
 if not state.get('bad_sources'):
  if healthy_since is None: healthy_since=time.monotonic()
  if time.monotonic()-healthy_since>=10: break
 else: healthy_since=None
else: raise RuntimeError('Sensors did not stay healthy for 10 seconds: '+str(state.get('bad_sources')))
call('/sensor_guard/arm',Trigger)
p=n.create_publisher(Bool,'/explore/resume',10)
# Discovery interval; no motion publisher is created here.
for i in range(15): rclpy.spin_once(n,timeout_sec=.1)
p.publish(Bool(data=True))
for i in range(10): rclpy.spin_once(n,timeout_sec=.1)
limit=state.get('forward_limit_mps',0.25)
print('ROVER_RESULT='+json.dumps({'message':f'Guard armed; exploration requested with a {limit:.2f} m/s forward ceiling.'}))
''')
    if ACTION == 'prepare':
        # Refuse to disrupt a running mapping session.
        alive = run(['sudo','-n','docker','exec',CONTAINER,'pgrep','-f','/rtabmap_slam/rtabmap'],check=False)
        if alive.returncode == 0: return {'message':'Mapping is already running. No processes changed.'}
        return start_mapping()
    if ACTION == 'new_map':
        speed = PAYLOAD.get('forward_mps', 0.25)
        # Validate before stopping or saving. Actual installation happens after clean shutdown.
        speed = validate_speed(speed)
        result = start_new_map(ROOT, CONTAINER, run, docker, ROS_BASE, snapshot, start_mapping, stop_factory_app,
            lambda launch, database: configure_speed(ROOT, speed, launch, database))
        try:
            return {**result, **verify_speed(docker, ROS_BASE, speed)}
        except Exception as error:
            raise RuntimeError(str(error) + ' Previous verified map: ' + result.get('database','not available')) from error
    if ACTION == 'control':
        saved=snapshot()  # Fail closed: do not kill the mapper if saving failed.
        # SIGINT gives RTAB-Map a chance to close its working DB before container shutdown.
        docker(ROS_BASE+'''for p in Path('/proc').iterdir():
 if not p.name.isdigit(): continue
 try:
  a=(p/'cmdline').read_bytes().split(b'\\0')
  if a and a[0].endswith(b'/rtabmap_slam/rtabmap'): os.kill(int(p.name),signal.SIGINT)
 except (OSError,ValueError): pass
print('ROVER_RESULT='+json.dumps({'message':'Mapper closing'}))
''')
        # A clean mapper exit is required before stopping other ROS services.
        for _ in range(60):
            if run(['sudo','-n','docker','exec',CONTAINER,'pgrep','-f','/rtabmap_slam/rtabmap'],check=False).returncode: break
            time.sleep(1)
        else: raise RuntimeError('Mapper has not exited. Saved snapshot is safe; control mode not started.')
        run(['sudo','-n','docker','stop','-t','30',CONTAINER],timeout=45)
        log=open('/home/ws/ugv.log','a')
        subprocess.Popen(['/home/ws/ugv_rpi/ugv-env/bin/python','/home/ws/ugv_rpi/app.py'],
            cwd='/home/ws/ugv_rpi',env={**os.environ,'XDG_RUNTIME_DIR':'/run/user/1000'},
            stdout=log,stderr=log,start_new_session=True,stdin=subprocess.DEVNULL)
        return {**saved,'message':'Saved and switched to the standard web control interface.'}

if __name__ == '__main__':
    try: print(json.dumps({'ok':True,**main()}))
    except Exception as e:
        print(json.dumps({'ok':False,'message':str(e)}));sys.exit(1)
