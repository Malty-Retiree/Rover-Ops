"""On-rover bench test. All commands and fake sensors stay in a test namespace."""
import json,time,subprocess,os,traceback,socket
from pathlib import Path
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile,DurabilityPolicy
from geometry_msgs.msg import Twist
from sensor_msgs.msg import LaserScan,CameraInfo
from nav_msgs.msg import Odometry
from rtabmap_msgs.msg import Info
from std_msgs.msg import String,Bool
from action_msgs.msg import GoalStatusArray,GoalStatus
from action_msgs.srv import CancelGoal
from std_srvs.srv import Trigger


def run():
    rclpy.init();n=Node('interlock_bench',namespace='/rover_guard_test')
    path=Path('/tmp/rover_guard_test.charging');path.unlink(missing_ok=True)
    log=open('/tmp/rover-guard-bench.log','w')
    child=subprocess.Popen(['python3','/home/ws/ugv_ws/rover_sensor_guard.py','--test-transport',
        '--ros-args','-r','__ns:=/rover_guard_test','-r','__node:=interlock_bench_driver'],stdout=log,stderr=subprocess.STDOUT)
    publishers={k:n.create_publisher(t,topic,10) for k,topic,t in [
        ('scan','scan',LaserScan),('camera','oak/rgb/camera_info',CameraInfo),('odom','odom',Odometry),('mapping','info',Info)]}
    types={'scan':LaserScan,'camera':CameraInfo,'odom':Odometry,'mapping':Info}
    command=n.create_publisher(Twist,'cmd_vel',10);goals=n.create_publisher(GoalStatusArray,'navigate_to_pose/_action/status',QoSProfile(depth=10,durability=DurabilityPolicy.TRANSIENT_LOCAL))
    status={};outputs=[];cancels=[];pauses=[];results=[]
    def on_status(m):status.update(json.loads(m.data))
    status_sub=n.create_subscription(String,'sensor_guard/status',on_status,
        QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL))
    output_sub=n.create_subscription(Twist,'sensor_guard/output',lambda m:outputs.append((time.monotonic(),m.linear.x,m.angular.z)),10)
    pause_sub=n.create_subscription(Bool,'explore/resume',lambda m:pauses.append(m.data),10)
    def cancel(req,res):cancels.append(time.monotonic());res.return_code=0;return res
    server=n.create_service(CancelGoal,'navigate_to_pose/_action/cancel_goal',cancel)
    arm=n.create_client(Trigger,'sensor_guard/arm');disarm=n.create_client(Trigger,'sensor_guard/disarm')
    def step(seconds,skip=None,drive=False,active=False):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            for k,p in publishers.items():
                if k==skip:continue
                msg=types[k]();msg.header.stamp=n.get_clock().now().to_msg()
                if k=='scan':msg.angle_increment=.01;msg.range_min=.02;msg.range_max=12.0;msg.ranges=[1.0]*20
                elif k=='camera':msg.width=640;msg.height=480;msg.k=[500.0,0.0,320.0,0.0,500.0,240.0,0.0,0.0,1.0]
                elif k=='odom':msg.pose.pose.orientation.w=1.0
                elif k=='mapping':msg.ref_id=1
                p.publish(msg)
            if drive:
                msg=Twist();msg.linear.x=.25;command.publish(msg)
            gs=GoalStatusArray()
            if active:
                g=GoalStatus();g.status=2;gs.status_list=[g]
            goals.publish(gs)
            rclpy.spin_once(n,timeout_sec=.03);time.sleep(.03)
    def call(client):
        assert client.wait_for_service(timeout_sec=5),'Bench service unavailable'
        f=client.call_async(Trigger.Request());rclpy.spin_until_future_complete(n,f,timeout_sec=3)
        assert f.done(),'Bench service timed out'
        return f.result()
    try:
        step(3,drive=True)
        assert status.get('test_transport') is True
        assert status['mode']=='DISARMED' and all(x==0 and z==0 for _,x,z in outputs)
        results.append('Startup rejects nonzero requests')
        path.write_text('operator charging hold')
        assert not call(arm).success
        results.append('Charging hold refuses arm')
        path.unlink();step(1)
        sources=[] if os.environ.get('ROVER_MANUAL_TEST_ONLY')=='1' else [('scan',2.5),('camera',3),('odom',2),('mapping',6)]
        for key,limit in sources:
            step(1)
            assert call(arm).success,'Could not arm isolated fake driver'
            outputs.clear();step(.5,drive=True,active=True)
            assert any(x>.2 for _,x,z in outputs),'Fake transport did not receive allowed command'
            before=len(cancels);step(limit+1.0,skip=key,drive=True,active=True)
            assert status.get('mode')=='FAULT',(key,status)
            assert outputs and outputs[-1][1:]==(0.0,0.0),(key,outputs[-3:])
            assert len(cancels)>before,'No cancellation requested'
            step(.7,drive=True)
            assert status['mode']=='FAULT' and outputs[-1][1:]==(0.0,0.0),'Recovery automatically rearmed'
            results.append(key+' loss: latched zero + cancel; no auto-resume')
        step(1);assert call(arm).success;step(.5,drive=True)
        outputs.clear();step(.9)
        assert outputs[-1][1:]==(0.0,0.0),'Command stream timeout did not stop'
        results.append('Command stream timeout stops within 0.4s plus timer')
        assert call(disarm).success;step(.5,drive=True)
        assert status['mode']=='DISARMED' and outputs[-1][1:]==(0.0,0.0)
        results.append('Explicit disarm blocks commands')
        # This socket exists only in the isolated fake-serial guard namespace.
        with socket.socket(socket.AF_UNIX) as manual:
            manual.settimeout(.6);manual.connect('/tmp/rover_guard_test.manual.sock')
            stream=manual.makefile('rwb',buffering=0)
            reply={};session=None;sequence=0
            def request(op,**extra):
                nonlocal reply,session,sequence
                value={'op':op,'challenge':reply.get('challenge')}
                if op not in ('hello','claim','stop'):
                    sequence+=1;value.update(session=session,seq=sequence)
                value.update(extra);stream.write(json.dumps(value).encode()+b'\n')
                step(.12)
                reply=json.loads(stream.readline());session=reply.get('session',session)
                assert reply.get('test_transport') is True,reply
                return reply
            def frame(axes=None,buttons=None,state='READY'):
                return request('frame',axes=axes or [0]*6,buttons=buttons or [0]*6,state=state,
                               mode='Drive',input_age_seconds=.01,reader_session='0123456789abcdef',safety_epoch=0)
            assert request('hello')['ok']
            assert request('claim')['ok'];assert not reply['manual_armed']
            assert not call(arm).success,'Autonomous arm bypassed manual ownership'
            results.append('Manual claim disarms and refuses autonomous arm')
            for _ in range(12):assert frame()['ok'],reply
            assert request('arm',operator_confirm=True,lead_clear=True,test_setup='wheels-up')['ok'],reply
            assert frame(buttons=[1,0,0,0,0,0],state='ACTIVE')['ok']
            outputs.clear()
            assert frame(axes=[0,-32767,0,0,0,0],buttons=[1,0,0,0,0,0],state='ACTIVE')['ok']
            step(.1,drive=True)
            assert outputs and any(abs(x-.1)<1e-6 for _,x,z in outputs),outputs[-5:]
            assert all(x<=.100001 for _,x,z in outputs),outputs[-5:]
            results.append('Manual motor-boundary limit wins over competing navigation cmd_vel')
            step(.6,drive=True)
            assert status['mode']=='DISARMED' and outputs[-1][1:]==(0.0,0.0),status
            assert not frame()['ok'],'Expired manual session resumed'
            results.append('Manual lease timeout latches zero/disarm despite continuing autonomous commands')
            stream.close()
        relay=subprocess.Popen(['python3','/home/ws/ugv_ws/rover_manual_relay.py','--test-socket'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            relay.stdin.write(b'{"op":"hello"}\n');relay.stdin.flush();step(.2)
            acknowledgement=json.loads(relay.stdout.readline())
            assert acknowledgement['test_transport'] is True and acknowledgement['guard_mode']=='DISARMED'
            relay.stdin.close();relay.wait(timeout=2)
            assert relay.returncode==0,relay.stderr.read().decode()
            results.append('Framed stdin/stdout relay reaches guard and exits cleanly on EOF')
        finally:
            if relay.poll() is None:relay.kill();relay.wait()
        return {'passed':True,'checks':results,'motor_transport':'FAKE ONLY','namespace':'/rover_guard_test'}
    finally:
        child.send_signal(2)
        try:child.wait(timeout=5)
        except subprocess.TimeoutExpired:child.kill();child.wait()
        path.unlink(missing_ok=True);n.destroy_node();rclpy.shutdown();log.close()

if __name__=='__main__':
    try:report=run()
    except Exception as e:
        report={'passed':False,'error':repr(e),'traceback':traceback.format_exc(),'log':Path('/tmp/rover-guard-bench.log').read_text()[-2500:]}
    Path('/tmp/rover-guard-bench-result.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed'] else 1)
