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

from accessory_ops import perform as accessory_perform
from capability_ops import capability_perform
from new_map_ops import start_new_map
from speed_ops import configure_speed, verify_speed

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
    """Read-only platform inventory for direct macOS Companion parity."""
    release={}
    try:
        for line in Path('/etc/os-release').read_text().splitlines():
            if '=' in line:
                key,value=line.split('=',1);release[key]=value.strip().strip('"')
    except OSError:pass
    container=run(['sudo','-n','docker','inspect','--format','{{.State.Running}}',CONTAINER],check=False)
    running=container.returncode==0 and container.stdout.strip()=='true'
    humble=running and run(['sudo','-n','docker','exec',CONTAINER,'test','-f','/opt/ros/humble/setup.bash'],check=False).returncode==0
    required=['rover_mapping.launch.py','rover_sensor_guard.py']
    return {'read_only':True,'machine':run(['uname','-m'],check=False).stdout.strip(),'os_id':release.get('ID'),
            'os_codename':release.get('VERSION_CODENAME'),'ros_distribution':'humble' if humble else None,
            'container_running':running,'reviewed_files':{name:(ROOT/name).is_file() for name in required}}

def main():
    if ACTION not in ALLOWED: raise RuntimeError('Unknown operation')
    if ACTION in {'stop','status','inspect','accessory_status','gimbal_stop','capability_status','ggwave_send'}: return operation()
    with open('/tmp/rover-ops-operation.lock', 'a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise RuntimeError('Another rover operation is still running.')
        return operation()

def operation():
    if ACTION=='inspect':
        if PAYLOAD:raise ValueError('Inspection does not accept parameters')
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
            from rover_speed import load_profile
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
        from rover_speed import validate_speed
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
