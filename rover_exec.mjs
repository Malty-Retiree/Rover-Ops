import {randomUUID} from 'node:crypto';
const reportTopic='/rover_report_'+randomUUID().replaceAll('-','_');
// Run an explicitly supplied maintenance script through the existing ROS node manager.
import fs from 'node:fs';
const source=fs.readFileSync(process.argv[2],'utf8');
const python=`import rclpy,json,traceback\nfrom std_msgs.msg import String\nrclpy.init()\nnode=rclpy.create_node('rover_maintenance_report')\npub=node.create_publisher(String,'${reportTopic}',rclpy.qos.QoSProfile(depth=1,durability=rclpy.qos.DurabilityPolicy.TRANSIENT_LOCAL))\nreport={}\ntry:\n${source.split('\n').map(l=>' '+l).join('\n')}\nexcept Exception as e:\n report={'error':str(e),'traceback':traceback.format_exc()}\nmsg=String();msg.data=json.dumps(report)\nfor _ in range(30):\n pub.publish(msg);rclpy.spin_once(node,timeout_sec=0.2)\nnode.destroy_node();rclpy.shutdown()\n`;
const quote=s=>"'"+s.replaceAll("'","'\\''")+"'";
const ws=new WebSocket('ws://100.118.151.26:5001');let done=false;
ws.addEventListener('open',()=>{ws.send(JSON.stringify({op:'subscribe',topic:reportTopic,type:'std_msgs/msg/String'}));ws.send(JSON.stringify({op:'call_service',id:'maintenance',service:'/vizanti/node/start',type:'vizanti_msgs/srv/ManageNode',args:{node:'python3 -c '+quote(python)}}));});
ws.addEventListener('message',e=>{const m=JSON.parse(e.data);if(m.id==='maintenance'&&m.result===false)console.error(JSON.stringify(m));if(m.id==='upload'&&m.result===false)console.error(JSON.stringify(m));if(m.topic===reportTopic&&!done){done=true;console.log(m.msg.data);ws.close();process.exit(JSON.parse(m.msg.data).error?1:0);}});
ws.addEventListener('error',e=>console.error(e.message));setTimeout(()=>process.exit(2),Number(process.env.ROVER_EXEC_TIMEOUT||30000));
