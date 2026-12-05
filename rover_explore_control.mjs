const value=process.argv[2]==='true';
const ws=new WebSocket('ws://100.118.151.26:5001');
ws.addEventListener('open',()=>{
  ws.send(JSON.stringify({op:'advertise',topic:'/explore/resume',type:'std_msgs/msg/Bool'}));
  ws.send(JSON.stringify({op:'publish',topic:'/explore/resume',msg:{data:value}}));
  console.log(value?'Exploration resume published':'Exploration pause published');
});
ws.addEventListener('message',e=>console.log(e.data));
ws.addEventListener('error',e=>console.error(e.message));
setTimeout(()=>ws.close(),Number(process.argv[3]||2)*1000);
