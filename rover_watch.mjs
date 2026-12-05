const duration = Number(process.argv[2] || 15);
const ws = new WebSocket('ws://100.118.151.26:5001');
const topics = [
  ['/map', 'nav_msgs/msg/OccupancyGrid'],
  ['/odom', 'nav_msgs/msg/Odometry'],
  ['/cmd_vel', 'geometry_msgs/msg/Twist'],
  ['/navigate_to_pose/_action/status', 'action_msgs/msg/GoalStatusArray'],
  ['/plan', 'nav_msgs/msg/Path'],
  ['/info', 'rtabmap_msgs/msg/Info'],
  ['/rosout', 'rcl_interfaces/msg/Log'],
];
const latest = {}, counts = {};
const warnings = new Set();
ws.addEventListener('open', () => {
  for (const [topic,type] of topics) ws.send(JSON.stringify({
    op:'subscribe', topic, type, throttle_rate:1000, queue_length:1,
  }));
});
ws.addEventListener('message', e => {
  const m=JSON.parse(e.data); if(m.op!=='publish') return;
  const d=m.msg; counts[m.topic]=(counts[m.topic]||0)+1;
  if(m.topic==='/map') latest.map={width:d.info.width,height:d.info.height,resolution:d.info.resolution,
    free:d.data.filter(v=>v===0).length,occupied:d.data.filter(v=>v>50).length};
  if(m.topic==='/odom') latest.odom={position:d.pose.pose.position,orientation:d.pose.pose.orientation};
  if(m.topic==='/cmd_vel') latest.velocity={linear:d.linear.x,angular:d.angular.z};
  if(m.topic.includes('_action/status')) latest.goals=d.status_list.map(s=>s.status);
  if(m.topic==='/plan') latest.planPoints=d.poses.length;
  if(m.topic==='/info') latest.mapping={refId:d.ref_id,loopClosureId:d.loop_closure_id,wm:d.wm_state?.length};
  if(m.topic==='/rosout' && d.level>=30) warnings.add(d.name+': '+d.msg.slice(0,250));
});
ws.addEventListener('error',e=>console.error(e.message));
setTimeout(()=>{console.log(JSON.stringify({counts,latest,warnings:[...warnings].slice(-15)},null,2));ws.close();},duration*1000);
