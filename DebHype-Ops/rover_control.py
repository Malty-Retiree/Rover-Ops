#!/usr/bin/env python3
"""Fixed rover operations, sent over authenticated SSH; no resident service."""
import sys, os, json, time, signal, subprocess, sqlite3, fcntl, base64
from pathlib import Path
ROOT = Path('/home/ws/ugv_ws')
CONTAINER = 'ugv_rpi_ros_humble'
ACTION = sys.argv[1] if len(sys.argv) in (2,3) else ''
PAYLOAD = json.loads(base64.b64decode(sys.argv[2], validate=True)) if len(sys.argv)==3 else {}
ALLOWED = {'status', 'inspect', 'prepare', 'explore', 'stop', 'save', 'control', 'clear_hold', 'new_map', 'test_map', 'accessory_status', 'lights', 'gimbal', 'gimbal_stop', 'camera_start', 'capability_status', 'ggwave_send'}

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
n=rclpy.create_node('rover_ops_request_'+__import__('uuid').uuid4().hex)
def call(name,typ,request=None,timeout=15):
 c=n.create_client(typ,name)
 try:
  if not c.wait_for_service(timeout_sec=5): raise RuntimeError(name+' unavailable')
  # Server discovery can precede discovery of this new client's reply reader.
  # Let DDS match both directions before sending the first request.
  ready=time.monotonic()+1.0
  while time.monotonic()<ready: rclpy.spin_once(n,timeout_sec=.1)
  # Only reads and idempotent Stop may be repeated after a lost reply.
  retry_safe=name.endswith(('/get_parameters','/get_state')) or name=='/sensor_guard/disarm'
  attempts=3 if retry_safe else 1
  for attempt in range(attempts):
   f=c.call_async(request if request is not None else typ.Request())
   rclpy.spin_until_future_complete(n,f,timeout_sec=timeout/attempts)
   if f.done() and not f.cancelled():
    v=f.result()
    if v is None: raise RuntimeError(name+' returned no response')
    if hasattr(v,'success') and not v.success: raise RuntimeError(v.message)
    return v
   c.remove_pending_request(f);f.cancel()
  raise RuntimeError(name+' timed out; request was not confirmed')
 finally:
  n.destroy_client(c)
'''
STOP = "call('/sensor_guard/disarm',Trigger)\n"

def ros_stop():
    running = run(['sudo','-n','docker','inspect','--format','{{.State.Running}}',CONTAINER],check=False)
    if running.returncode or running.stdout.strip() != 'true':
        return {'message':'ROS container is already stopped; no guarded controller to disarm.'}
    guard = run(['sudo','-n','docker','exec',CONTAINER,'pgrep','-f','rover_sensor_guard.py'],check=False)
    if guard.returncode == 1:
        return {'message':'ROS container has no active guarded controller; it is already safe to prepare a new map.'}
    if guard.returncode != 0:
        raise RuntimeError('Cannot establish guarded controller state before Stop')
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


def create_session(root, test_mode=False):
    required = ['rover_mapping.launch.py', 'rover_bringup.launch.py', 'rover_sensor_guard.py', 'rover_manual.py', 'rover_manual_relay.py', 'rover_manual_connect.py','rover_preview.py','rover_navigation_feedback.py', 'rover_oak.yaml', 'rover_fastdds.xml']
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
    database = root / (('rtabmap-test_' if test_mode else 'rtabmap-ops_') + token + '.db')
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
actual=None
# Retry this read-only query during DDS startup; never restart a possibly live map.
for attempt in range(3):
 f=c.call_async(request);rclpy.spin_until_future_complete(n,f,timeout_sec=5)
 if f.done() and f.result() is not None and f.result().values:
  actual=f.result().values[0].string_value;break
if actual is None: raise RuntimeError('Cannot verify new database path; inspect the running session before retrying New map')
if actual != ''' + expected + ''': raise RuntimeError('Mapper database does not match the requested fresh session')
end=time.monotonic()+15
while time.monotonic()<end:
 rclpy.spin_once(n,timeout_sec=.1)
 if state.get('mode')=='DISARMED' and Path(actual).is_file(): break
else: raise RuntimeError('New session has not confirmed DISARMED and a new database')
print('ROVER_RESULT='+json.dumps({'new_database':actual,'new_map_ready':True,'guard':'DISARMED'}))
''', timeout=100)


def start_new_map(root, container, run, docker, ros_base, snapshot, start_mapping, stop_factory=None, configure=None, test_mode=False):
    saved = {}
    try:
        active = mapper_running(run, container)
        if active:
            docker(ros_base + "call('/sensor_guard/disarm',Trigger)\nprint('ROVER_RESULT='+json.dumps({'message':'Stopped for new map preparation'}))")
        if not active and stop_factory is not None:
            stop_factory()
        database, launch = create_session(root, test_mode=test_mode)
        # Snapshot disarms and pauses before copying when the mapper is alive.
        saved = {} if test_mode else (snapshot() if active else save_stopped_database(root))
        if saved and (saved.get('integrity') != 'ok' or not Path(saved.get('database', '')).is_file()):
            raise RuntimeError('Previous map save is not verified; fresh session not started')
        if active and not saved and not test_mode:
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
        result = {**saved, **verified, 'test_mapping': test_mode, 'message': ('Test map' if test_mode else 'Fresh map') + ' started; motors DISARMED. ' +
                  ('Previous-map backup skipped; existing files retained. ' if test_mode else 'Previous map saved and verified. ' if saved else 'No previous mapping database was found. ') +
                  'Verify healthy sensors and center the sticks. Connect the controller, confirm the floor is clear, then explicitly arm manual drive.'}
        return result
    except Exception as error:
        location = ' Previous verified map: ' + saved['database'] if saved.get('integrity') == 'ok' else ''
        raise RuntimeError(('Test mapping' if test_mode else 'Start New Map') + ' did not complete: ' + str(error) + location +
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


BUNDLED_SPEED_FILES = {'rover_speed.py': '"""Shared, validated next-session forward speed for navigation and motor guard."""\nimport json\nimport math\nfrom pathlib import Path\n\nMIN_SPEED = 0.10\nMAX_SPEED = 1.30  # Waveshare UGV Rover published chassis maximum, not an autonomy guarantee.\nDEFAULT_SPEED = 0.25\n\n\ndef validate_speed(value):\n    if isinstance(value, bool) or not isinstance(value, (float, int)):\n        raise ValueError(\'Forward speed must be a number in m/s\')\n    speed = float(value)\n    if not math.isfinite(speed) or not MIN_SPEED <= speed <= MAX_SPEED:\n        raise ValueError(\'Forward speed must be between 0.10 and 1.30 m/s\')\n    return speed\n\n\ndef load_profile(root=Path(\'/home/ws/ugv_ws\')):\n    path = root / \'rover-ops-speed.json\'\n    if not path.exists():\n        return DEFAULT_SPEED\n    # Invalid profiles fail startup instead of silently raising the speed.\n    return validate_speed(json.loads(path.read_text())[\'forward_mps\'])\n', 'rover_sensor_guard.py': '#!/usr/bin/env python3\n"""Latched sensor interlock at the rover\'s serial motor-command boundary.\n\nProduction starts DISARMED. A charging hold blocks arming. No automatic resume.\n--test-transport uses a fake serial port and requires an isolated ROS namespace.\n"""\nimport json\nimport math\nimport os\nimport sys\nimport time\nfrom pathlib import Path\nfrom rover_speed import load_profile, validate_speed\nfrom rover_manual import ManualLease, LocalEndpoint\n\nLIMITS = {\'scan\': 2.5, \'camera\': 3.0, \'odom\': 2.0, \'mapping\': 6.0}\n\n\nclass Gate:\n    def __init__(self, stable_seconds=10.0, forward_limit=0.25):\n        self.forward_limit = validate_speed(forward_limit)\n        self.mode = \'DISARMED\'\n        self.reason = \'Operator arm required\'\n        self.seen = {}\n        self.healthy_since = None\n        self.stable_seconds = stable_seconds\n\n    def observe(self, name, now, stamp_age):\n        self.seen[name] = (now, stamp_age)\n\n    def bad_sources(self, now):\n        bad = []\n        for name, limit in LIMITS.items():\n            sample = self.seen.get(name)\n            if sample is None:\n                bad.append(name + \': missing\')\n                continue\n            received, initial_age = sample\n            age = now - received\n            source_age = initial_age + age\n            if not math.isfinite(initial_age) or initial_age < -1 or age > limit or source_age > limit:\n                bad.append(name + \': stale/invalid frame\')\n        return bad\n\n    def tick(self, now, charging=False):\n        bad = self.bad_sources(now)\n        if bad or charging:\n            self.healthy_since = None\n        elif self.healthy_since is None:\n            self.healthy_since = now\n        if self.mode == \'ARMED\' and (bad or charging):\n            self.mode = \'FAULT\'\n            self.reason = \'Charging hold\' if charging else \'; \'.join(bad)\n        return self.mode\n\n    def arm(self, now, charging=False):\n        self.tick(now, charging)\n        if charging:\n            return False, \'Charging hold: disconnect lead and explicitly clear operator hold first\'\n        bad = self.bad_sources(now)\n        if bad:\n            return False, \'; \'.join(bad)\n        if self.healthy_since is None or now - self.healthy_since < self.stable_seconds:\n            return False, f\'Need {self.stable_seconds:g}s continuously healthy sensors\'\n        self.mode, self.reason = \'ARMED\', \'Operator armed\'\n        return True, self.reason\n\n    def disarm(self):\n        self.mode, self.reason = \'DISARMED\', \'Operator disarmed\'\n\n    def command(self, x, z, now, charging=False):\n        self.tick(now, charging)\n        if self.mode != \'ARMED\':\n            return 0.0, 0.0\n        if not math.isfinite(x) or not math.isfinite(z):\n            self.mode, self.reason = \'FAULT\', \'Non-finite velocity command\'\n            return 0.0, 0.0\n        # Preserve the vendor driver\'s angular minimum, with explicit ceilings.\n        x, z = max(-0.10, min(self.forward_limit, x)), max(-0.35, min(0.35, z))\n        if x == 0 and 0 < abs(z) < 0.2:\n            z = math.copysign(0.2, z)\n        return x, z\n\n\ndef main():\n    test_mode = \'--test-transport\' in sys.argv\n    if test_mode:\n        sys.argv.remove(\'--test-transport\')\n    import rclpy\n    from rclpy.qos import qos_profile_sensor_data, QoSProfile, DurabilityPolicy\n    from geometry_msgs.msg import Twist\n    from sensor_msgs.msg import LaserScan, CameraInfo\n    from nav_msgs.msg import Odometry\n    from rtabmap_msgs.msg import Info\n    from action_msgs.msg import GoalStatusArray\n    from action_msgs.srv import CancelGoal\n    from std_msgs.msg import Bool, String\n    from std_srvs.srv import Trigger\n    import serial\n    if test_mode:\n        class FakeSerial:\n            def __init__(self, *args, **kwargs):\n                self.write_timeout = 0.1\n            def write(self, data):\n                return len(data)\n            def close(self):\n                pass\n        serial.Serial = FakeSerial\n    # Import only here: the vendor module opens /dev/ttyAMA0 at import time.\n    from ugv_bringup.ugv_driver import UgvDriver, ser\n    ser.write_timeout = 0.1\n    rclpy.init()\n\n    class GuardedDriver(UgvDriver):\n        def __init__(self):\n            self.gate = Gate(stable_seconds=0.5 if test_mode else 10.0,\n                             forward_limit=0.25 if test_mode else load_profile())\n            self.last_command = None\n            self.last_effects = 0.0\n            self.goal_active = False\n            self.cancel_pending = None\n            self.low_voltage = False\n            self.last_output = (0.0, 0.0)\n            self.manual = None\n            self.manual_endpoint = None\n            super().__init__(\'ugv_driver\')\n            self.destroy_subscription(self.cmd_vel_sub_)\n            self.cmd_vel_sub_ = self.create_subscription(Twist, \'cmd_vel\', self.cmd_vel_callback, 1)\n            if test_mode and not self.get_namespace().startswith(\'/rover_guard_test\'):\n                raise RuntimeError(\'Fake transport requires /rover_guard_test namespace\')\n            self.hold_path = Path(\'/tmp/rover_guard_test.charging\' if test_mode else\n                                  \'/home/ws/ugv_ws/rover_charging.lock\')\n            qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)\n            self.status_pub = self.create_publisher(String, \'sensor_guard/status\', qos)\n            self.output_pub = self.create_publisher(Twist, \'sensor_guard/output\', 10)\n            self.pause_pub = self.create_publisher(Bool, \'explore/resume\', 10)\n            self.cancel = self.create_client(CancelGoal, \'navigate_to_pose/_action/cancel_goal\')\n            self.source_subs = []\n            for key, topic, typ in [(\'scan\',\'scan\',LaserScan), (\'camera\',\'oak/rgb/camera_info\',CameraInfo),\n                                    (\'odom\',\'odom\',Odometry), (\'mapping\',\'info\',Info)]:\n                self.source_subs.append(self.create_subscription(\n                    typ, topic, lambda msg,k=key:self.heartbeat(k,msg), qos_profile_sensor_data))\n            self.goal_sub = self.create_subscription(GoalStatusArray, \'navigate_to_pose/_action/status\',\n                self.goals, QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL))\n            self.arm_srv = self.create_service(Trigger, \'sensor_guard/arm\', self.arm)\n            self.disarm_srv = self.create_service(Trigger, \'sensor_guard/disarm\', self.disarm)\n            self.control_timer = self.create_timer(0.05, self.control)\n            self.status_timer = self.create_timer(0.5, self.status)\n            self.send_zero()\n            self.manual = ManualLease(self.manual_stop, self.manual_arm,\n                lambda: {\'guard_mode\': self.gate.mode, \'guard_reason\': self.gate.reason,\n                         \'bad_sources\': self.gate.bad_sources(time.monotonic()),\n                         \'charging_hold\': self.hold_path.exists(), \'test_transport\': test_mode,\n                         \'last_output\': self.last_output})\n            self.manual_endpoint = LocalEndpoint(self.manual,\n                \'/tmp/rover_guard_test.manual.sock\' if test_mode else \'/home/ws/ugv_ws/.rover-manual.sock\')\n            self.send_zero()\n\n        def heartbeat(self, key, msg):\n            stamp = msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9\n            ros_now = self.get_clock().now().nanoseconds / 1e9\n            valid=True\n            if key==\'scan\':\n                valid=len(msg.ranges)>=10 and msg.angle_increment>0 and msg.range_max>msg.range_min>=0 and any(not math.isnan(v) for v in msg.ranges)\n            elif key==\'camera\':\n                valid=msg.width>0 and msg.height>0 and msg.k[0]>0 and msg.k[4]>0\n            elif key==\'odom\':\n                p=msg.pose.pose.position;q=msg.pose.pose.orientation\n                valid=all(math.isfinite(v) for v in [p.x,p.y,p.z,q.x,q.y,q.z,q.w,msg.twist.twist.linear.x,msg.twist.twist.angular.z]) and abs(q.x*q.x+q.y*q.y+q.z*q.z+q.w*q.w-1)<0.1\n            elif key==\'mapping\':\n                valid=msg.ref_id>0\n            self.gate.observe(key, time.monotonic(), ros_now-stamp if valid else math.nan)\n\n        def goals(self, msg):\n            self.goal_active = any(g.status in (1,2,3) for g in msg.status_list)\n\n        def send(self, x, z):\n            msg = Twist();msg.linear.x = float(x);msg.angular.z = float(z)\n            try:\n                UgvDriver.cmd_vel_callback(self, msg)\n                self.last_output = (x, z)\n                if rclpy.ok():self.output_pub.publish(msg)\n            except Exception as e:\n                self.serial_fault(e)\n\n        def serial_fault(self, error):\n            reason = \'Serial write failed: \' + str(error)\n            changed = self.gate.mode != \'FAULT\' or self.gate.reason != reason\n            self.gate.mode, self.gate.reason = \'FAULT\', reason\n            self.last_command = None\n            if self.manual is not None:\n                # Do not call halt(): its Stop callback disarms and could clear the fault.\n                self.manual.armed = False\n                self.manual.reason = reason\n            if changed:\n                self.get_logger().error(reason)\n\n        def joint_states_callback(self, msg):\n            self.accessory_write(UgvDriver.joint_states_callback, msg)\n\n        def led_ctrl_callback(self, msg):\n            self.accessory_write(UgvDriver.led_ctrl_callback, msg)\n\n        def accessory_write(self, callback, msg):\n            if self.gate.mode == \'FAULT\':\n                return\n            try:\n                callback(self, msg)\n            except (serial.SerialException, OSError) as error:\n                self.serial_fault(error)\n                # A failed accessory write must stop autonomy too. Never retry the\n                # accessory request or recursively retry a failed zero command.\n                self.send_zero()\n                self.stop_effects()\n\n        def send_zero(self):\n            self.send(0.0, 0.0)\n\n        def cmd_vel_callback(self, msg):\n            # Manual lease owns the motor boundary, never a competing cmd_vel publisher.\n            if self.manual is not None and self.manual.holder is not None:\n                return\n            now = time.monotonic();self.last_command = now\n            self.send(*self.gate.command(msg.linear.x, msg.angular.z, now, self.hold_path.exists()))\n\n        def voltage_callback(self, msg):\n            # Avoid the vendor\'s blocking audio/sleep callback inside the safety executor.\n            self.low_voltage = 0.1 < msg.data < 9.0\n            if self.low_voltage:\n                self.gate.mode, self.gate.reason = \'FAULT\', \'Base voltage below 9 V\'\n                self.send_zero()\n\n        def arm(self, request, response):\n            if self.manual is not None and self.manual.holder is not None:\n                response.success=False;response.message=\'Manual owner active; autonomous arm refused\'\n                return response\n            if self.low_voltage:\n                response.success=False;response.message=\'Base voltage below 9 V\';return response\n            response.success, response.message = self.gate.arm(time.monotonic(), self.hold_path.exists())\n            self.status();return response\n\n        def disarm(self, request, response):\n            if self.manual is not None:\n                self.manual.halt(\'Operator guard Stop; explicit manual arm required\')\n            self.gate.disarm();self.last_effects=0;self.send_zero();self.stop_effects()\n            response.success=True;response.message=\'Disarmed; explicit arm required\'\n            self.status();return response\n\n        def manual_stop(self, reason):\n            self.gate.disarm();self.gate.reason=reason\n            self.last_command=None\n            self.send_zero()\n            if rclpy.ok():self.stop_effects()\n\n        def manual_arm(self):\n            if self.low_voltage:\n                return False, \'Base voltage below 9 V\'\n            if self.goal_active:\n                self.stop_effects()\n                return False, \'Navigation goal still active; wait for cancellation before manual arm\'\n            return self.gate.arm(time.monotonic(), self.hold_path.exists())\n\n        def stop_effects(self):\n            self.pause_pub.publish(Bool(data=False))\n            if self.cancel.service_is_ready() and (self.cancel_pending is None or self.cancel_pending.done()):\n                self.cancel_pending=self.cancel.call_async(CancelGoal.Request())\n\n        def control(self):\n            now = time.monotonic();before = self.gate.mode\n            if self.manual_endpoint is not None:\n                self.manual_endpoint.poll(now)\n            self.gate.tick(now, self.hold_path.exists())\n            if self.manual is not None and self.manual.armed and self.gate.mode != \'ARMED\':\n                self.manual.halt(self.gate.reason)\n            if self.gate.mode != \'ARMED\':\n                self.send_zero()\n                if now-self.last_effects>=1.0:\n                    self.stop_effects();self.last_effects=now\n            elif self.manual is not None and self.manual.holder is not None:\n                self.send(*self.gate.command(*self.manual.output(now), now, self.hold_path.exists()))\n                if now-self.last_effects>=1.0:\n                    self.stop_effects();self.last_effects=now\n            elif self.last_command is None or now-self.last_command>0.4:\n                self.send_zero()  # Upstream command-stream timeout, even with healthy sensors.\n            if self.gate.mode != before:\n                self.get_logger().error(\'INTERLOCK \'+self.gate.mode+\': \'+self.gate.reason)\n                self.status()\n\n        def status(self):\n            now=time.monotonic()\n            d={\'mode\':self.gate.mode,\'reason\':self.gate.reason,\'charging_hold\':self.hold_path.exists(),\n               \'forward_limit_mps\':self.gate.forward_limit,\n               \'test_transport\':test_mode,\'bad_sources\':self.gate.bad_sources(now),\n               \'receive_age\':{k:round(now-v[0],3) for k,v in self.gate.seen.items()},\n               \'last_output\':self.last_output,\'command_timeout\':self.last_command is None or now-self.last_command>0.4}\n            if self.manual is not None:\n                d.update(self.manual.status(now))\n            d[\'control_owner\']=\'DEBHYPE_MANUAL\' if self.manual is not None and self.manual.holder is not None else \'AUTONOMY\' if self.gate.mode==\'ARMED\' else \'NONE\'\n            self.status_pub.publish(String(data=json.dumps(d)))\n\n    driver = None\n    try:\n        driver = GuardedDriver()\n        rclpy.spin(driver)\n    except KeyboardInterrupt:\n        pass\n    finally:\n        if driver is not None:\n            driver.send_zero()\n            if driver.manual_endpoint is not None:driver.manual_endpoint.close()\n            driver.destroy_node()\n        ser.close()\n        if rclpy.ok():rclpy.shutdown()\n\n\nif __name__ == \'__main__\':\n    main()\n', 'rover_mapping.launch.py': '"""RTAB-Map + Nav2 + Vizanti for the Waveshare Pi rover.\n\nLaunch stationary by default. Start explore_lite separately after checking\nthe browser map. Vendor files are read, never changed.\n"""\nfrom datetime import datetime\nfrom pathlib import Path\nimport yaml\n\nfrom ament_index_python.packages import get_package_share_directory\nfrom launch import LaunchDescription\nfrom launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, LogInfo, GroupAction, SetEnvironmentVariable, ExecuteProcess\nfrom launch.launch_description_sources import PythonLaunchDescriptionSource\nfrom launch_ros.actions import Node\n\n\ndef include(package, relative, **arguments):\n    return IncludeLaunchDescription(\n        PythonLaunchDescriptionSource(\n            str(Path(get_package_share_directory(package)) / relative)\n        ),\n        launch_arguments=arguments.items(),\n    )\n\n\ndef generate_launch_description():\n    workspace = Path(\'/home/ws/ugv_ws\')\n    import sys\n    if str(workspace) not in sys.path: sys.path.insert(0, str(workspace))\n    from rover_speed import load_profile\n    forward_speed = load_profile(workspace)\n    stamp = datetime.now().strftime(\'%Y%m%d_%H%M%S\')\n    database = workspace / f\'rtabmap-autonomous_{stamp}.db\'\n    config_path = workspace / \'rover_navigation.yaml\'\n    vendor_config = Path(get_package_share_directory(\'ugv_nav\')) / \'param/slam_nav.yaml\'\n    config = yaml.safe_load(vendor_config.read_text())\n\n    controller = config[\'controller_server\'][\'ros__parameters\']\n    controller.pop(\'ontroller_frequency\', None)\n    controller[\'controller_frequency\'] = 10.0\n    controller.pop(\'goal_checker_plugin\', None)\n    controller[\'goal_checker_plugins\'] = [\'goal_checker\']\n    controller[\'progress_checker\'].update(\n        required_movement_radius=0.2, movement_time_allowance=30.0\n    )\n    controller[\'FollowPath\'].update(\n        max_vel_x=forward_speed, max_speed_xy=forward_speed, max_vel_theta=0.35,\n        rotate_to_heading_angular_vel=0.35, max_angular_accel=0.5,\n        acc_lim_x=0.3, decel_lim_x=-0.3,\n        acc_lim_theta=0.5, decel_lim_theta=-0.5,\n        trans_stopped_velocity=0.02, debug_trajectory_details=False,\n    )\n    for name in (\'local_costmap\', \'global_costmap\'):\n        costmap = config[name][name][\'ros__parameters\']\n        costmap[\'robot_base_frame\'] = \'base_footprint\'\n        # Conservative circular clearance around the standard 253 x 231 mm rover.\n        costmap[\'robot_radius\'] = 0.20\n        costmap.pop(\'footprint\', None)\n        costmap[\'static_layer\'][\'map_topic\'] = \'/map\'\n        costmap[\'inflation_layer\'][\'inflation_radius\'] = 0.30\n    config[\'velocity_smoother\'][\'ros__parameters\'].update(\n        max_velocity=[forward_speed, 0.0, 0.35],\n        min_velocity=[-0.10, 0.0, -0.35],\n        max_accel=[0.3, 0.0, 0.5],\n        max_decel=[-0.3, 0.0, -0.5],\n        velocity_timeout=0.5,\n    )\n    config[\'behavior_server\'][\'ros__parameters\'].update(\n        max_rotational_vel=0.35, min_rotational_vel=0.10,\n        rotational_acc_lim=0.5,\n    )\n    config_path.write_text(yaml.safe_dump(config, sort_keys=False))\n\n    mapping = Node(\n        package=\'rtabmap_slam\', executable=\'rtabmap\', name=\'rtabmap\',\n        output=\'screen\', sigterm_timeout=\'30\', sigkill_timeout=\'30\',\n        parameters=[{\n            \'use_sim_time\': False,\n            \'frame_id\': \'base_footprint\', \'map_frame_id\': \'map\',\n            \'database_path\': str(database),\n            \'subscribe_rgb\': True, \'subscribe_depth\': True,\n            \'subscribe_scan\': True, \'subscribe_odom_info\': False,\n            \'approx_sync\': True, \'sync_queue_size\': 30,\n            \'topic_queue_size\': 10,\n            \'qos_image\': 2, \'qos_camera_info\': 2,\n            \'qos_scan\': 2, \'qos_odom\': 2,\n            \'Rtabmap/DetectionRate\': \'2.0\',\n            \'Reg/Force3DoF\': \'true\',\n            \'Grid/Sensor\': \'0\', \'Grid/RangeMax\': \'8.0\',\n            \'Mem/IncrementalMemory\': \'true\',\n            \'DbSqlite3/InMemory\': \'false\',\n            \'DbSqlite3/Synchronous\': \'2\',\n        }],\n        remappings=[\n            (\'odom\', \'/odom\'), (\'scan\', \'/scan\'),\n            (\'rgb/image\', \'/oak/rgb/image_rect\'),\n            (\'rgb/camera_info\', \'/oak/rgb/camera_info\'),\n            (\'depth/image\', \'/oak/stereo/image_raw\'),\n            (\'map\', \'/map\'), (\'grid_map\', \'/map\'),\n        ],\n    )\n    return LaunchDescription([\n        DeclareLaunchArgument(\'use_rviz\', default_value=\'false\'),\n        LogInfo(msg=f\'Database for this run: {database}\'),\n        LogInfo(msg=\'Browser map: configure the rover hostname or address; websocket port 5001\'),\n        LogInfo(msg=\'Exploration is NOT started. No navigation goals are sent by this launcher.\'),\n        IncludeLaunchDescription(PythonLaunchDescriptionSource(str(workspace / \'rover_bringup.launch.py\')),\n            launch_arguments={\'use_rviz\':\'false\'}.items()),\n        GroupAction([\n            SetEnvironmentVariable(\'FASTRTPS_DEFAULT_PROFILES_FILE\', str(workspace / \'rover_fastdds.xml\')),\n            include(\'ugv_vision\', \'launch/oak_d_lite.launch.py\', params_file=str(workspace / \'rover_oak.yaml\')),\n        ]),\n        ExecuteProcess(cmd=[\'python3\', str(workspace / \'rover_preview.py\')], name=\'rover_preview\', output=\'screen\'),\n        ExecuteProcess(cmd=[\'python3\', str(workspace / \'rover_navigation_feedback.py\')], name=\'rover_navigation_feedback\', output=\'screen\'),\n        mapping,\n        include(\'nav2_bringup\', \'launch/navigation_launch.py\',\n                use_sim_time=\'False\', autostart=\'True\',\n                use_composition=\'False\', use_respawn=\'False\',\n                params_file=str(config_path)),\n        include(\'vizanti_server\', \'launch/vizanti_server.launch.py\',\n                host=\'0.0.0.0\', port=\'5100\', port_rosbridge=\'5001\',\n                flask_debug=\'false\'),\n    ])\n', 'rover_manual.py': '"""Single-owner manual lease at the existing motor guard; authenticated local IPC.\n\nNo serial imports. Only the guard\'s ROS executor may call the supplied effects.\nThe SSH relay reaches this Unix socket; no TCP listener or ROS velocity publisher.\n"""\nimport json\nimport math\nimport os\nfrom pathlib import Path\nimport secrets\nimport selectors\nimport socket\nimport stat\nimport fcntl\n\nLEASE_SECONDS = 0.40\n# The motor lease remains 0.40 s. This only accommodates a delayed authenticated\n# round trip on the persistent DebHype SSH relay without turning a stale frame\n# into a valid motor command.\nCHALLENGE_SECONDS = 0.75\nINPUT_SECONDS = 0.15\nFORWARD_LIMIT = 0.10\nYAW_LIMIT = 0.25\nSOCKET_PATH = \'/home/ws/ugv_ws/.rover-manual.sock\'\n\n\ndef axis(value):\n    value = value / 32767\n    return 0.0 if abs(value) <= .08 else math.copysign((abs(value) - .08) / .92, value)\n\n\nclass ManualLease:\n    def __init__(self, on_stop, on_arm, health=lambda: {}):\n        self.on_stop, self.on_arm, self.health = on_stop, on_arm, health\n        self.holder = self.session = None\n        self.armed = False\n        self.expires = 0.0\n        self.seq = 0\n        self.challenges = {}\n        self.sample = None\n        self.neutral_since = None\n        self.reason = \'No manual owner; explicit connection and arm required\'\n        self.reader = None\n        self.epoch = None\n\n    def halt(self, reason):\n        self.armed = False\n        self.reason = reason\n        self.on_stop(reason)\n\n    def revoke(self, reason):\n        self.halt(reason)\n        self.holder = self.session = None\n        self.sample = None\n        self.neutral_since = None\n\n    def tick(self, now):\n        if self.holder is not None and now >= self.expires:\n            self.revoke(\'Manual connection timed out; reconnect and explicitly arm again\')\n\n    def lost(self, peer):\n        self.challenges.pop(peer, None)\n        if peer == self.holder:\n            self.revoke(\'Manual connection closed; explicit arm required\')\n\n    def status(self, now):\n        self.tick(now)\n        return {\'owner\': \'DEBHYPE_MANUAL\' if self.holder is not None else \'NONE\',\n                \'manual_armed\': self.armed, \'manual_reason\': self.reason,\n                \'lease_remaining_seconds\': max(0, self.expires-now) if self.holder is not None else 0,\n                \'lease_timeout_seconds\': LEASE_SECONDS,\n                \'manual_forward_limit_mps\': FORWARD_LIMIT,\n                \'manual_yaw_limit_rad_s\': YAW_LIMIT,\n                **self.health()}\n\n    def output(self, now):\n        self.tick(now)\n        if not self.armed or not self.sample:\n            return 0.0, 0.0\n        axes, buttons, mode, state = self.sample\n        if mode != \'Drive\' or state != \'READY\' or buttons[4]:\n            return 0.0, 0.0\n        return -axis(axes[1])*FORWARD_LIMIT, -axis(axes[3])*YAW_LIMIT\n\n    def handle(self, peer, request, now):\n        self.tick(now)\n        result = {}\n        try:\n            if not isinstance(request, dict):\n                raise ValueError(\'Object request required\')\n            op = request.get(\'op\')\n            if op not in (\'hello\', \'claim\', \'frame\', \'arm\', \'stop\', \'release\'):\n                raise ValueError(\'Unknown manual operation\')\n            if op == \'stop\':\n                self.halt(\'Operator manual Stop; explicit arm required\')\n                self.neutral_since = None\n            elif op != \'hello\':\n                token, sent = self.challenges.get(peer, (None, -math.inf))\n                if token is None or request.get(\'challenge\') != token or not 0 <= now-sent <= CHALLENGE_SECONDS:\n                    raise ValueError(\'Expired or invalid round-trip challenge\')\n                if op == \'claim\':\n                    if self.holder is not None:\n                        raise ValueError(\'Manual control already owned; release or wait for expiry\')\n                    self.halt(\'Manual connected DISARMED; center, Ready and explicit arm required\')\n                    self.holder, self.session = peer, secrets.token_hex(24)\n                    self.seq, self.expires = 0, now+LEASE_SECONDS\n                    self.sample, self.neutral_since = None, None\n                    self.reader, self.epoch = None, None\n                    result[\'session\'] = self.session\n                else:\n                    if peer != self.holder or request.get(\'session\') != self.session:\n                        raise ValueError(\'Not the current manual owner\')\n                    seq = request.get(\'seq\')\n                    if type(seq) is not int or seq <= self.seq:\n                        raise ValueError(\'Duplicate or reordered request\')\n                    self.seq = seq\n                    if op == \'release\':\n                        self.revoke(\'Manual owner released; explicit arm required\')\n                    elif op == \'frame\':\n                        self.receive_frame(request, now)\n                    elif op == \'arm\':\n                        if request.get(\'operator_confirm\') is not True or request.get(\'lead_clear\') is not True or request.get(\'test_setup\') not in (\'wheels-up\', \'floor-clear\'):\n                            raise ValueError(\'Explicit operator setup confirmation required\')\n                        if (self.sample is None or self.neutral_since is None or now-self.neutral_since < 1 or\n                                self.sample[2:] != (\'Drive\', \'READY\') or any(self.sample[1]) or\n                                self.expires-now <= 0):\n                            raise ValueError(\'Release buttons, center controls for one second and press/release Ready first\')\n                        ok, message = self.on_arm()\n                        if not ok:\n                            raise ValueError(message)\n                        self.armed, self.reason = True, \'Operator armed manual control; hold trigger to drive\'\n            result.update(ok=True, **self.status(now))\n        except (ValueError, TypeError, KeyError) as error:\n            if peer == self.holder:\n                self.revoke(\'Invalid manual request: \'+str(error))\n            result = {\'ok\': False, \'error\': str(error), **self.status(now)}\n        token = secrets.token_hex(16)\n        self.challenges[peer] = (token, now)\n        result[\'challenge\'] = token\n        return result\n\n    def receive_frame(self, request, now):\n        axes, buttons = request.get(\'axes\'), request.get(\'buttons\')\n        age, mode, state = request.get(\'input_age_seconds\'), request.get(\'mode\'), request.get(\'state\')\n        reader, epoch = request.get(\'reader_session\'), request.get(\'safety_epoch\')\n        if (type(axes) is not list or len(axes) != 6 or\n                any(type(v) is not int or not -32767 <= v <= 32767 for v in axes) or\n                type(buttons) is not list or len(buttons) != 6 or any(type(v) is not int or v not in (0,1) for v in buttons) or\n                type(age) not in (int,float) or not math.isfinite(age) or not 0 <= age <= INPUT_SECONDS or\n                mode not in (\'Drive\',\'Camera\') or state not in (\'LOCKED\',\'READY\',\'ACTIVE\',\'STOPPED\') or\n                type(reader) is not str or len(reader) != 16 or any(c not in \'0123456789abcdef\' for c in reader) or\n                type(epoch) is not int or not 0 <= epoch <= 2**53):\n            raise ValueError(\'Invalid or stale controller frame\')\n        if self.reader is not None and (reader != self.reader or epoch < self.epoch):\n            raise ValueError(\'Controller restarted or safety sequence went backwards\')\n        if self.armed and self.epoch is not None and epoch != self.epoch:\n            self.halt(\'Controller Stop, enable release or mode transition; explicit arm required\')\n        self.reader, self.epoch = reader, epoch\n        old_mode = self.sample[2] if self.sample else mode\n        neutral = all(axis(axes[i]) == 0 for i in (0,1,3,4,5))\n        if neutral and not any(buttons) and mode == \'Drive\' and state == \'READY\':\n            if self.neutral_since is None:\n                self.neutral_since = now\n        else:\n            self.neutral_since = None\n        if buttons[4] or state == \'STOPPED\':\n            self.halt(\'Operator manual Stop; explicit arm required\')\n        elif self.armed and (mode != \'Drive\' or old_mode != mode or state not in (\'READY\',\'ACTIVE\')):\n            self.halt(\'Input mode changed; explicit arm required\')\n        self.sample = (list(axes), list(buttons), mode, state)\n        self.expires = now+LEASE_SECONDS\n\n\nclass LocalEndpoint:\n    """Bounded nonblocking IPC, polled only by the guard executor."""\n    def __init__(self, lease, path=SOCKET_PATH):\n        self.lease, self.path = lease, Path(path)\n        self.selector = selectors.DefaultSelector()\n        self.lock = open(str(self.path)+\'.lock\', \'a\')\n        os.chmod(self.lock.name, 0o600)\n        fcntl.flock(self.lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n        if self.path.is_symlink():\n            raise RuntimeError(\'Refusing symlink at manual socket\')\n        if self.path.exists():\n            info = self.path.stat()\n            if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():\n                raise RuntimeError(\'Unexpected file at manual socket\')\n            self.path.unlink()\n        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n        self.server.bind(str(self.path))\n        os.chmod(self.path, 0o600)\n        self.server.listen(4)\n        self.server.setblocking(False)\n        self.selector.register(self.server, selectors.EVENT_READ, None)\n        self.peers = {}\n\n    def drop(self, connection):\n        peer = self.peers.pop(connection, None)\n        if peer:\n            self.lease.lost(peer[\'id\'])\n            self.selector.unregister(connection)\n        connection.close()\n\n    def poll(self, now):\n        self.lease.tick(now)\n        for key, mask in self.selector.select(0)[:8]:\n            connection, peer = key.fileobj, key.data\n            if peer is None:\n                client, _ = self.server.accept()\n                if len(self.peers) >= 4:\n                    client.close();continue\n                client.setblocking(False)\n                peer = {\'id\': secrets.token_hex(16), \'in\': b\'\', \'out\': b\'\', \'seen\': now}\n                self.peers[client] = peer\n                self.selector.register(client, selectors.EVENT_READ, peer)\n                continue\n            try:\n                if mask & selectors.EVENT_WRITE:\n                    sent = connection.send(peer[\'out\'])\n                    peer[\'out\'] = peer[\'out\'][sent:]\n                    if not peer[\'out\']:\n                        self.selector.modify(connection, selectors.EVENT_READ, peer)\n                elif mask & selectors.EVENT_READ:\n                    raw = connection.recv(4097)\n                    if not raw:\n                        self.drop(connection);continue\n                    peer[\'in\'] += raw\n                    if len(peer[\'in\']) > 4096:\n                        raise ValueError(\'Oversize request\')\n                    if b\'\\n\' in peer[\'in\']:\n                        line, remaining = peer[\'in\'].split(b\'\\n\', 1)\n                        if remaining:\n                            raise ValueError(\'Only one outstanding request allowed\')\n                        request = json.loads(line)\n                        response = self.lease.handle(peer[\'id\'], request, now)\n                        peer.update({\'in\': b\'\', \'out\': json.dumps(response,allow_nan=False).encode()+b\'\\n\', \'seen\': now})\n                        self.selector.modify(connection, selectors.EVENT_WRITE, peer)\n            except (OSError, ValueError, TypeError):\n                self.drop(connection)\n        for connection, peer in list(self.peers.items()):\n            if now-peer[\'seen\'] > 1:\n                self.drop(connection)\n\n    def close(self):\n        for connection in list(self.peers):\n            self.drop(connection)\n        self.selector.close()\n        self.server.close()\n        self.path.unlink(missing_ok=True)\n        self.lock.close()\n', 'rover_manual_relay.py': '"""Framed stdin/stdout relay to the guard\'s private socket. No serial/motor APIs."""\nimport argparse\nimport json\nimport os\nimport select\nimport socket\nimport sys\nimport time\n\n\ndef main():\n    parser = argparse.ArgumentParser(description=__doc__)\n    parser.add_argument(\'--test-socket\', action=\'store_true\')\n    args = parser.parse_args()\n    path = \'/tmp/rover_guard_test.manual.sock\' if args.test_socket else \'/home/ws/ugv_ws/.rover-manual.sock\'\n    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:\n        client.settimeout(.6)\n        client.connect(path)\n        os.set_blocking(sys.stdin.fileno(), False)\n        pending = b\'\'\n        deadline = time.monotonic()+1\n        while time.monotonic() < deadline:\n            readable, _, _ = select.select([sys.stdin], [], [], .1)\n            if not readable:\n                continue\n            raw = os.read(sys.stdin.fileno(), 4097)\n            if not raw:\n                return\n            pending += raw\n            if len(pending) > 4096:\n                raise ValueError(\'Oversize relay request\')\n            if b\'\\n\' not in pending:\n                continue\n            line, rest = pending.split(b\'\\n\', 1)\n            if rest:\n                raise ValueError(\'Only one outstanding request allowed\')\n            json.loads(line)\n            client.sendall(line+b\'\\n\')\n            reply = b\'\'\n            while b\'\\n\' not in reply:\n                part = client.recv(4097-len(reply))\n                if not part:\n                    raise OSError(\'Guard connection closed\')\n                reply += part\n                if len(reply) > 4096:\n                    raise ValueError(\'Oversize guard response\')\n            if not reply.endswith(b\'\\n\') or reply.count(b\'\\n\') != 1:\n                raise ValueError(\'Invalid guard response framing\')\n            sys.stdout.buffer.write(reply);sys.stdout.buffer.flush()\n            pending = b\'\'\n            deadline = time.monotonic()+1\n\n\nif __name__ == \'__main__\':\n    try:\n        main()\n    except (OSError, ValueError) as error:\n        print(\'Manual connection unavailable: \'+str(error), file=sys.stderr)\n        raise SystemExit(1)\n', 'rover_manual_connect.py': '"""SSH entry point: refuse Standard-mode conflicts, then reach the existing guard."""\nimport os\nimport subprocess\nimport sys\n\n\ndef main():\n    stock = subprocess.run([\'pgrep\',\'-f\',\'^/home/ws/ugv_rpi/ugv-env/bin/python /home/ws/ugv_rpi/app[.]py$\'],capture_output=True)\n    if stock.returncode != 1:\n        raise RuntimeError(\'Standard controller active or unknown; prepare a disarmed ROS session first\')\n    container = subprocess.run([\'sudo\',\'-n\',\'docker\',\'inspect\',\'--format\',\'{{.State.Running}}\',\'ugv_rpi_ros_humble\'],text=True,capture_output=True)\n    if container.returncode or container.stdout.strip() != \'true\':\n        raise RuntimeError(\'ROS session is not running; nothing started or armed\')\n    os.execvp(\'sudo\',[\'sudo\',\'-n\',\'docker\',\'exec\',\'-i\',\'ugv_rpi_ros_humble\',\n                      \'python3\',\'/home/ws/ugv_ws/rover_manual_relay.py\'])\n\n\nif __name__==\'__main__\':\n    try:main()\n    except RuntimeError as error:\n        print(str(error),file=sys.stderr)\n        raise SystemExit(1)\n', 'rover_preview.py': '"""Demand-driven, bounded JPEG preview. Never changes camera or mapping inputs."""\nimport time\n\nMAX_WIDTH = 640\nMAX_HEIGHT = 360\nMAX_JPEG_BYTES = 32 * 1024\nPREVIEW_TOPIC = \'/rover/preview/image/compressed\'\nINPUT_TOPIC = \'/oak/rgb/image_rect\'\n\n\ndef encode_preview(frame):\n    import cv2\n    height, width = frame.shape[:2]\n    scale = min(1.0, MAX_WIDTH/width, MAX_HEIGHT/height)\n    if scale < 1:\n        frame = cv2.resize(frame, (max(1, int(width*scale)), max(1, int(height*scale))), interpolation=cv2.INTER_AREA)\n    # Enforce the byte budget even for unusually detailed/noisy scenes.\n    for _ in range(8):\n        for quality in (45, 35, 25):\n            ok, encoded = cv2.imencode(\'.jpg\', frame, [cv2.IMWRITE_JPEG_QUALITY, quality])\n            if ok and encoded.nbytes <= MAX_JPEG_BYTES:\n                return encoded.tobytes()\n        height, width = frame.shape[:2]\n        frame = cv2.resize(frame, (max(1, width//2), max(1, height//2)), interpolation=cv2.INTER_AREA)\n    raise ValueError(\'Preview could not fit its JPEG byte budget\')\n\n\ndef make_node():\n    from cv_bridge import CvBridge\n    from rclpy.node import Node\n    from rclpy.qos import qos_profile_sensor_data\n    from sensor_msgs.msg import Image, CompressedImage\n\n    class Preview(Node):\n        def __init__(self):\n            super().__init__(\'rover_preview\')\n            self.bridge = CvBridge()\n            self.publisher = self.create_publisher(CompressedImage, PREVIEW_TOPIC, 1)\n            self.input = None\n            self.latest = None\n            self.received = 0.0\n            self.last_error = 0.0\n            self.timer = self.create_timer(1.0, self.tick)\n\n        def receive(self, message):\n            self.latest, self.received = message, time.monotonic()\n\n        def tick(self):\n            if self.publisher.get_subscription_count() == 0:\n                if self.input is not None:\n                    self.destroy_subscription(self.input)\n                    self.input = None\n                self.latest = None\n                return\n            if self.input is None:\n                self.input = self.create_subscription(Image, INPUT_TOPIC, self.receive, qos_profile_sensor_data)\n                return\n            message = self.latest\n            if message is None or time.monotonic()-self.received > 2:\n                return\n            self.latest = None\n            try:\n                frame = self.bridge.imgmsg_to_cv2(message, desired_encoding=\'bgr8\')\n                preview = CompressedImage()\n                preview.header = message.header\n                preview.format = \'jpeg\'\n                preview.data = encode_preview(frame)\n                self.publisher.publish(preview)\n            except Exception as error:\n                if time.monotonic()-self.last_error >= 10:\n                    self.get_logger().warning(\'Preview frame skipped: \'+str(error))\n                    self.last_error = time.monotonic()\n    return Preview()\n\n\ndef main():\n    import rclpy\n    rclpy.init()\n    node = make_node()\n    try:\n        rclpy.spin(node)\n    except KeyboardInterrupt:\n        pass\n    finally:\n        node.destroy_node()\n        if rclpy.ok():\n            rclpy.shutdown()\n\n\nif __name__ == \'__main__\': main()\n', 'rover_navigation_feedback.py': '"""Small, read-only Nav2 feedback relay for the Humble ROS bridge."""\nimport json\nimport time\n\nINPUT_TOPIC = \'/navigate_to_pose/_action/feedback\'\nOUTPUT_TOPIC = \'/rover/navigation/feedback\'\n\n\ndef feedback_payload(message):\n    f = message.feedback\n    def duration(value):\n        return {\'sec\': int(value.sec), \'nanosec\': int(value.nanosec)}\n    return {\'goal_id\': {\'uuid\': [int(v) for v in message.goal_id.uuid]}, \'feedback\': {\n        \'distance_remaining\': float(f.distance_remaining),\n        \'navigation_time\': duration(f.navigation_time),\n        \'estimated_time_remaining\': duration(f.estimated_time_remaining),\n        \'number_of_recoveries\': int(f.number_of_recoveries)}}\n\n\ndef make_node():\n    from rclpy.node import Node\n    from rclpy.qos import qos_profile_sensor_data\n    from nav2_msgs.action import NavigateToPose\n    from std_msgs.msg import String\n    class Relay(Node):\n        def __init__(self):\n            super().__init__(\'rover_navigation_feedback\')\n            self.publisher = self.create_publisher(String, OUTPUT_TOPIC, 1)\n            self.latest = None\n            self.received = 0.0\n            self.subscription = self.create_subscription(\n                NavigateToPose.Impl.FeedbackMessage, INPUT_TOPIC, self.receive, qos_profile_sensor_data)\n            self.timer = self.create_timer(1.0, self.tick)\n        def receive(self, message):\n            self.latest, self.received = message, time.monotonic()\n        def tick(self):\n            message, self.latest = self.latest, None\n            if message is None or time.monotonic()-self.received > 2 or self.publisher.get_subscription_count()==0:\n                return\n            try:\n                payload=json.dumps(feedback_payload(message),allow_nan=False,separators=(\',\', \':\'))\n            except (ValueError,TypeError,OverflowError):\n                return\n            self.publisher.publish(String(data=payload))\n    return Relay()\n\n\ndef main():\n    import rclpy\n    rclpy.init();node=make_node()\n    try:\n        rclpy.spin(node)\n    except KeyboardInterrupt:\n        pass\n    finally:\n        node.destroy_node()\n        if rclpy.ok():rclpy.shutdown()\n\n\nif __name__==\'__main__\':main()\n'}  # Replaced by build.sh with the reviewed application resources.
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

def wait_for_mapping_container():
    deadline = time.monotonic() + 15
    first_running = None
    started_at = None
    initial = True
    while time.monotonic() < deadline:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        result = run(['sudo', '-n', 'docker', 'inspect', '--format', '{{json .State}}', CONTAINER],
                     timeout=remaining)
        state = json.loads(result.stdout)
        status = state['Status']
        now = time.monotonic()
        if now >= deadline:
            break
        if status == 'running' and state['Running'] is True and state['StartedAt']:
            if first_running is None:
                first_running, started_at = now, state['StartedAt']
            elif state['StartedAt'] != started_at:
                raise RuntimeError('ROS container restarted during readiness check')
            elif now - first_running >= 3:
                return
        elif initial and status in {'created', 'exited'}:
            run(['sudo', '-n', 'docker', 'start', CONTAINER], timeout=deadline - now)
        elif first_running is not None or status != 'created':
            raise RuntimeError(f"ROS container {status} during startup "
                               f"(exit={state.get('ExitCode')}, OOMKilled={state.get('OOMKilled')})")
        initial = False
        time.sleep(min(0.25, max(0, deadline - time.monotonic())))
    raise RuntimeError('Timed out waiting for three seconds of stable ROS container readiness')


def start_mapping(launch_path=None):
    manual_session = launch_path is not None
    launch_path = launch_path or ROOT/'rover_mapping.launch.py'
    required=['rover_mapping.launch.py','rover_bringup.launch.py','rover_sensor_guard.py','rover_manual.py','rover_manual_relay.py','rover_manual_connect.py','rover_preview.py','rover_navigation_feedback.py','rover_oak.yaml','rover_fastdds.xml']
    for f in required:
        if not (ROOT/f).is_file(): raise RuntimeError('Missing commissioned configuration: '+f)
    # The operator confirms the lead is clear in the app. Remove only the manual charging hold.
    if (ROOT/'rover_charging.lock').exists(): raise RuntimeError('Charging hold active. Confirm supply disconnected in the app first.')
    stop_factory_app()
    wait_for_mapping_container()
    try:
        run(['sudo','-n','docker','exec','-d',CONTAINER,'bash','-lc',
             'source /opt/ros/humble/setup.bash; source /home/ws/ugv_ws/install/setup.bash; '
             'export UGV_MODEL=ugv_rover LDLIDAR_MODEL=ld19; '
             'exec ros2 launch '+str(launch_path)+' use_rviz:=false '
             '>> /home/ws/ugv_ws/rover-ops-mapping.log 2>&1'])
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as error:
        raise RuntimeError('Mapping launch unconfirmed. Inspect the session before retrying. '
                           + str(error)) from error
    if manual_session:
        return {'message': 'Mapping launch requested. Waiting for DISARMED confirmation.'}
    # Explorer waits for the map; immediately pause it. Guard starts disarmed regardless.
    run(['sudo','-n','docker','exec','-d',CONTAINER,'bash','-lc',
         'source /opt/ros/humble/setup.bash; source /home/ws/ugv_ws/install/setup.bash; '
         'exec ros2 run explore_lite explore --ros-args '
         '--params-file /home/ws/ugv_ws/install/explore_lite/share/explore_lite/config/params.yaml '
         '-p use_sim_time:=false -p min_frontier_size:=0.3 -p return_to_init:=false '
         '>> /home/ws/ugv_ws/rover-ops-explore.log 2>&1'])
    return {'message':'Mapping starting, stationary. Wait for fresh sensors, then choose Explore.'}

def inspection():
    """Inventory only: no ROS call, file write, service start, or motor action."""
    release={}
    try:
        for line in Path('/etc/os-release').read_text().splitlines():
            if '=' in line:
                key,value=line.split('=',1);release[key]=value.strip().strip('"')
    except OSError: pass
    machine=run(['uname','-m'],check=False).stdout.strip()
    container=run(['sudo','-n','docker','inspect','--format','{{.State.Running}}',CONTAINER],check=False)
    running=container.returncode==0 and container.stdout.strip()=='true'
    humble=False
    if running:
        humble=run(['sudo','-n','docker','exec',CONTAINER,'test','-f','/opt/ros/humble/setup.bash'],check=False).returncode==0
    required=['rover_mapping.launch.py','rover_sensor_guard.py']
    return {'read_only':True,'machine':machine,'os_id':release.get('ID'),'os_codename':release.get('VERSION_CODENAME'),
            'ros_distribution':'humble' if humble else None,'container_running':running,
            'reviewed_files':{name:(ROOT/name).is_file() for name in required}}

def main():
    if ACTION not in ALLOWED: raise RuntimeError('Unknown operation')
    if ACTION in {'stop','status','inspect','accessory_status','gimbal_stop','capability_status','ggwave_send'}: return operation()
    with open('/tmp/rover-ops-operation.lock', 'a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise RuntimeError('Another rover operation is still running.')
        return operation()

def operation():
    if ACTION=='inspect':
        if PAYLOAD: raise ValueError('Inspection does not accept parameters')
        return inspection()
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
''', timeout=120)
    if ACTION == 'prepare':
        # Refuse to disrupt a running mapping session.
        alive = run(['sudo','-n','docker','exec',CONTAINER,'pgrep','-f','/rtabmap_slam/rtabmap'],check=False)
        if alive.returncode == 0: return {'message':'Mapping is already running. No processes changed.'}
        return start_mapping()
    if ACTION in {'new_map', 'test_map'}:
        speed = PAYLOAD.get('forward_mps', 0.25)
        # Validate before stopping or saving. Actual installation happens after clean shutdown.
        speed = validate_speed(speed)
        result = start_new_map(ROOT, CONTAINER, run, docker, ROS_BASE, snapshot, start_mapping, stop_factory_app,
            lambda launch, database: configure_speed(ROOT, speed, launch, database), test_mode=ACTION == 'test_map')
        try:
            return {**result, **verify_speed(docker, ROS_BASE, speed)}
        except Exception as error:
            recovery = ' No backup copy was requested for this test run.' if ACTION == 'test_map' else ' Previous verified map: ' + result.get('database','not available')
            raise RuntimeError(str(error) + recovery) from error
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
