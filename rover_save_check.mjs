const python = `
import json,os,glob,sqlite3,time
import rclpy
from std_msgs.msg import String
base='/home/ws/ugv_ws/rtabmap-autonomous_20261129_012152'
rclpy.init()
node=rclpy.create_node('map_save_check')
publisher=node.create_publisher(String,'/map_save_report',10)
report={}
deadline=time.time()+120
while time.time()<deadline:
    try:
        backup=base+'.db.back'
        if not os.path.exists(backup):
            time.sleep(2);continue
        if os.path.getsize(backup)!=os.path.getsize(base+'.db'):
            time.sleep(2);continue
        c=sqlite3.connect('file:'+backup+'?mode=ro',uri=True)
        check=c.execute('PRAGMA quick_check').fetchall()
        if check!=[('ok',)]:
            c.close();time.sleep(2);continue
        report={'backup_integrity':'ok','nodes':c.execute('SELECT count(*) FROM Node').fetchone()[0],
                'sensor_records':c.execute('SELECT count(*) FROM Data').fetchone()[0],
                'files':{os.path.basename(p):os.path.getsize(p) for p in glob.glob(base+'.*')}}
        c.close()
        break
    except Exception as e:
        report={'error':str(e)};time.sleep(2)
if not report: report={'error':'Backup is not complete yet'}
msg=String();msg.data=json.dumps(report)
for _ in range(12):
    publisher.publish(msg);rclpy.spin_once(node,timeout_sec=0.25)
node.destroy_node();rclpy.shutdown()
`;
const quote=s=>"'"+s.replaceAll("'","'\\''")+"'";
const ws=new WebSocket('ws://100.118.151.26:5001');
const timeout=setTimeout(()=>{console.error('Map verification still pending');ws.close();process.exitCode=1;},140000);
ws.addEventListener('open',()=>{
 ws.send(JSON.stringify({op:'subscribe',topic:'/map_save_report',type:'std_msgs/msg/String'}));
 ws.send(JSON.stringify({op:'call_service',id:'startcheck',service:'/vizanti/node/start',type:'vizanti_msgs/srv/ManageNode',args:{node:'python3 -c '+quote(python)}}));
});
ws.addEventListener('message',e=>{
 const m=JSON.parse(e.data);
 if(m.op==='service_response')console.log(JSON.stringify(m));
 if(m.op==='publish'&&m.topic==='/map_save_report'){console.log(m.msg.data);clearTimeout(timeout);ws.close();}
});
