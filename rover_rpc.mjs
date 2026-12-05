// ROS bridge service client for this rover's authorized mapping session.
const calls = JSON.parse(process.argv[2]);
const ws = new WebSocket('ws://100.118.151.26:5001');
const pending = new Map();
const deadline = setTimeout(() => {
  console.error('Timed out:', [...pending.values()]);
  ws.close(); process.exitCode = 1;
}, Number(process.env.RPC_TIMEOUT_MS || 15000));
ws.addEventListener('open', () => {
  calls.forEach((call, i) => {
    const id = `rover_${i}`;
    pending.set(id, call.service);
    ws.send(JSON.stringify({op: 'call_service', id, ...call}));
  });
});
ws.addEventListener('message', event => {
  const msg = JSON.parse(event.data);
  if (msg.op === 'service_response' && pending.has(msg.id)) {
    console.log(JSON.stringify({service: pending.get(msg.id), ...msg}));
    pending.delete(msg.id);
    if (!pending.size) { clearTimeout(deadline); ws.close(); }
  } else if (msg.op === 'status') {
    console.log(JSON.stringify(msg));
  }
});
ws.addEventListener('error', e => { console.error(e.message); process.exitCode = 1; });
