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
