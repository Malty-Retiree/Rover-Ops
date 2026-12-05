import array,json,math,subprocess,threading,time,wave
from pathlib import Path
import ggwave
ggwave.disableLog();rate=48000
r=Path.home()/'.local/share/rover-ops';paths=[];tests=[]
for label,device in [('dock','plughw:CARD=UD3000,DEV=0'),('computer','plughw:CARD=sofhdadsp,DEV=0')]:
 x=array.array('f',ggwave.encode('DebHype '+label,protocolId=0,volume=20));p=r/('probe-'+label+'.wav');paths.append(p)
 with wave.open(str(p),'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate);w.writeframes(array.array('h',(round(v*32767) for v in x)).tobytes())
 tests.append((label,device,p))
recordings={}
for label,device in [('dock','plughw:CARD=UD3000,DEV=0'),('computer','plughw:CARD=sofhdadsp,DEV=0')]:
 proc=subprocess.Popen(['arecord','-q','-D',device,'-t','raw','-f','S16_LE','-r','48000','-c','2','-d','10'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
 rec={'process':proc,'data':b''};recordings[label]=rec
 def read(rec):rec['data']=rec['process'].stdout.read()
 t=threading.Thread(target=read,args=(rec,));rec['thread']=t;t.start()
try:
 time.sleep(1)
 for label,device,path in tests:
  print('PLAYING '+label,flush=True)
  p=subprocess.run(['aplay','-q','-D',device,str(path)],capture_output=True,timeout=8)
  print(label+' result '+str(p.returncode)+' '+p.stderr.decode()[:160],flush=True);time.sleep(1)
 result={}
 for label,rec in recordings.items():
  rec['process'].wait(timeout=12);rec['thread'].join(2)
  if rec['process'].returncode:result[label]={'error':rec['process'].stderr.read().decode()[:300]};continue
  pcm=array.array('h',rec['data']);channels={}
  for channel in [0,1]:
   samples=array.array('f',(v/32768 for v in pcm[channel::2]));data=samples.tobytes();instance=ggwave.init();messages=[]
   for i in range(0,len(data),4096):
    value=ggwave.decode(instance,data[i:i+4096])
    if value:messages.append(value.decode(errors='replace'))
   ggwave.free(instance);channels[str(channel)]={'messages':messages,'rms':math.sqrt(sum(v*v for v in samples)/len(samples)),'peak':max(abs(v) for v in samples)}
  result[label]=channels
 print(json.dumps(result,indent=2));(r/'audio-probe.json').write_text(json.dumps(result,indent=2))
finally:
 for rec in recordings.values():
  if rec['process'].poll() is None:rec['process'].terminate()
 for p in paths:p.unlink(missing_ok=True)
