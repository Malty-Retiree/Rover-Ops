"""Onboard GGWave service: local send socket and restricted read-only monitoring."""
import argparse
import array
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import select
import signal
import socketserver
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import wave
from ggwave_store import Store,MODES
try:
    import ggwave
except ImportError:
    ggwave=None

RATE=48000

class AudioService:
    def __init__(self,state_dir,spool_dir,stop,capture_device="plughw:CARD=Camera,DEV=0",playback_device="plughw:CARD=Device,DEV=0",factory_url="http://127.0.0.1:5000/playAudio"):
        self.capture_device=capture_device;self.playback_device=playback_device;self.factory_url=factory_url
        self.state_dir=state_dir;self.spool_dir=spool_dir;self.stop=stop
        self.store=Store(state_dir/'messages.sqlite3')
        self.lock=threading.RLock();self.codec_lock=threading.Lock()
        self.available=ggwave is not None
        self.capture_at=0.;self.error='';self.started=time.time();self.transmitting=False
        self.capture_restarts=0;self.decode_errors=0;self.last_decoded=None;self.last_decoded_at=0.;self.input_peak=0.;self.input_clipping=0;self.echoes=0;self.pending_payload=None;self.echo=threading.Event()
        self.echo_until=0.;self.last_tx_error='';self.last_signal_at=0.
        if self.available:ggwave.disableLog()

    def snapshot(self,after=0):
        with self.lock:
            now=time.time();ready=0<=now-self.capture_at<3
            state='Transmitting' if self.transmitting else 'Listening' if ready else 'Microphone unavailable'
            if not self.available:state='Communications add-on unavailable'
            if self.stop.is_set():state='Stopped';ready=False
            return {'updated_at':now,'started_at':self.started,'listening':ready,'state':state,
                    'capture_device':self.capture_device,'playback_device':self.playback_device,
                    'capture_at':self.capture_at,'capture_error':self.error,'last_tx_error':self.last_tx_error,
                    'capture_restarts':self.capture_restarts,'self_echoes_suppressed':self.echoes,
                    'raw_audio_saved':False,'communications_available':self.available,'decode_errors':self.decode_errors,'input_peak':self.input_peak,'input_clipping':self.input_clipping,**self.store.snapshot(after)}

    def decoded(self,payload):
        try:
            text=payload.decode('utf-8')
            if any(ord(c)<32 and c not in '\n\r\t' for c in text):raise ValueError('Non-text packet')
        except (ValueError,UnicodeDecodeError):
            with self.lock:self.decode_errors+=1
            return
        with self.lock:
            now=time.monotonic()
            if payload==self.last_decoded and now-self.last_decoded_at<0.6:return
            self.last_decoded=payload;self.last_decoded_at=now
            if payload==self.pending_payload and time.monotonic()<self.echo_until:
                self.echoes+=1;self.echo.set();return
        identity=self.store.receive(payload)
        print(json.dumps({'event':'received','message_id':identity,'bytes':len(payload)}),flush=True)

    def capture(self):
        while not self.stop.is_set():
            if not self.available:
                self.stop.wait(5)
                continue
            process=None;instances=[]
            try:
                with self.codec_lock:instances=[ggwave.init() for _ in range(3)]
                process=subprocess.Popen(['arecord','-q','-D',self.capture_device,'-t','raw','-f','S16_LE','-c','2','-r',str(RATE)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
                pending=b'';last_frame=time.monotonic()
                while not self.stop.is_set():
                    if process.poll() is not None:raise RuntimeError(process.stderr.read().decode()[:250] or 'Microphone process ended')
                    readable,_,_=select.select([process.stdout],[],[],0.5)
                    if not readable:
                        if time.monotonic()-last_frame>3:raise RuntimeError('Microphone stopped delivering samples')
                        continue
                    data=process.stdout.read1(16384)
                    if not data:raise RuntimeError('Microphone stream ended')
                    last_frame=time.monotonic()
                    with self.lock:self.capture_at=time.time();self.error=''
                    pending+=data
                    while len(pending)>=4096:
                        frame,pending=pending[:4096],pending[4096:]
                        stereo=array.array('h',frame)
                        with self.lock:
                            self.input_peak=max(abs(v) for v in stereo)/32768
                            self.input_clipping=sum(abs(v)>=32760 for v in stereo)
                        channels=[array.array('f',(v/32768 for v in stereo[0::2])),array.array('f',(v/32768 for v in stereo[1::2])),array.array('f',((stereo[i]+stereo[i+1])/65536 for i in range(0,len(stereo),2)))]
                        for instance,mono in zip(instances,channels):
                            with self.codec_lock:payload=ggwave.decode(instance,mono.tobytes())
                            if payload:self.decoded(payload)
            except Exception as error:
                with self.lock:self.capture_at=0;self.error=str(error)[:250];self.capture_restarts+=1
                print(json.dumps({'event':'capture_error','error':str(error)[:250]}),flush=True)
            finally:
                if process and process.poll() is None:
                    process.terminate()
                    try:process.wait(timeout=3)
                    except subprocess.TimeoutExpired:process.kill();process.wait()
                with self.codec_lock:
                    for instance in instances:ggwave.free(instance)
            self.stop.wait(5)

    def transmit(self):
        while not self.stop.is_set():
            if not self.available:
                self.stop.wait(5)
                continue
            if time.time()-self.capture_at>=3:self.stop.wait(1);continue
            message=self.store.take()
            if not message:self.stop.wait(0.5);continue
            identity=message['id'];path=self.spool_dir/('ggwave_'+identity+'.wav')
            success=False;error='No local acoustic confirmation'
            try:
                with self.codec_lock:audio=array.array('f',ggwave.encode(message['text'],protocolId=MODES[message['mode']],volume=20))
                duration=len(audio)/RATE
                pcm=array.array('h',(max(-32768,min(32767,round(v*32767))) for v in audio))
                with wave.open(str(path),'wb') as output:
                    output.setnchannels(1);output.setsampwidth(2);output.setframerate(RATE);output.writeframes(pcm.tobytes())
                with self.lock:
                    self.transmitting=True;self.pending_payload=message['text'].encode();self.echo_until=time.monotonic()+90
                for attempt in range(3):
                    if self.stop.is_set():break
                    self.echo.clear()
                    try:
                        if self.factory_url is None:raise RuntimeError('Direct workstation playback')
                        request=urllib.request.Request(self.factory_url,data=urllib.parse.urlencode({'audio_file':path.name}).encode())
                        with urllib.request.urlopen(request,timeout=3) as response:
                            result=json.load(response)
                        if not result.get('success'):raise RuntimeError('Factory playback rejected request')
                    except Exception:
                        # In ROS mode the factory app can be absent; use the same speaker directly.
                        playback=subprocess.run(['aplay','-q','-D',self.playback_device,str(path)],capture_output=True,timeout=duration+4)
                        if playback.returncode:raise RuntimeError('Speaker unavailable: '+playback.stderr.decode()[:160])
                    deadline=time.monotonic()+duration+2
                    while not self.stop.is_set() and time.monotonic()<deadline:
                        if self.echo.wait(0.1):success=True;break
                    if success:break
                    self.stop.wait(1)
                if not success and self.stop.is_set():error='Service stopped during transmission'
            except Exception as exception:error=str(exception)[:250]
            finally:
                self.store.finish(identity,'sent' if success else 'failed','' if success else error)
                with self.lock:
                    self.transmitting=False;self.echo_until=time.monotonic()+1
                    self.last_tx_error='' if success else error
                path.unlink(missing_ok=True)
            self.stop.wait(1.2)

    def heartbeat(self):
        while not self.stop.is_set():
            self.save();self.stop.wait(2)
        self.save()

    def save(self):
        temporary=self.state_dir/'latest.json.tmp'
        temporary.write_text(json.dumps(self.snapshot(),ensure_ascii=False)+'\n');temporary.replace(self.state_dir/'latest.json')


def make_http(bind,port,allowed,service):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.client_address[0] not in allowed:self.send_error(403);return
            parsed=urllib.parse.urlparse(self.path)
            if parsed.path not in ('/state','/health'):self.send_error(404);return
            try:
                after=int(urllib.parse.parse_qs(parsed.query).get('after',['0'])[0])
                if after<0:raise ValueError()
            except ValueError:self.send_error(400);return
            data=service.snapshot(after)
            if parsed.path=='/health':data={k:data[k] for k in ['updated_at','listening','state']}
            payload=json.dumps(data,ensure_ascii=False).encode()
            self.send_response(200 if parsed.path!='/health' or data['listening'] else 503)
            self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
        def log_message(self,*_):pass
    return ThreadingHTTPServer((bind,port),Handler)


def make_socket(path,service):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(3)
            try:
                raw=self.rfile.readline(4097)
                if len(raw)>4096:raise ValueError('Request too large')
                request=json.loads(raw)
                if request.get('action')=='send':
                    identity=service.store.enqueue(request.get('text'),request.get('mode','fast'))
                    result={'queued':True,'message_id':identity}
                elif request.get('action')=='status':result=service.snapshot()
                else:raise ValueError('Unknown action')
            except Exception as error:result={'error':str(error)}
            self.wfile.write(json.dumps(result).encode()+b'\n')
    path.unlink(missing_ok=True)
    server=socketserver.ThreadingUnixStreamServer(str(path),Handler)
    path.chmod(0o600)
    return server


def main():
    import os
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind',default='127.0.0.1');parser.add_argument('--port',type=int,default=9474)
    parser.add_argument('--state-dir',type=Path,default=Path.home()/'.local/state/rover-ggwave')
    parser.add_argument('--socket',type=Path,default=Path('/run/rover-ggwave/control.sock'))
    parser.add_argument('--spool-dir',type=Path,default=Path('/home/ws/ugv_rpi/sounds/others'))
    args=parser.parse_args();args.state_dir.mkdir(parents=True,exist_ok=True)
    stop=threading.Event()
    def end(*_):stop.set()
    signal.signal(signal.SIGTERM,end);signal.signal(signal.SIGINT,end)
    service=AudioService(args.state_dir,args.spool_dir,stop)
    http=make_http(args.bind,args.port,{'127.0.0.1',args.bind,'100.94.206.76'},service)
    unix=make_socket(args.socket,service)
    threads=[threading.Thread(target=target) for target in [service.capture,service.transmit,service.heartbeat]]
    for server in [http,unix]:threading.Thread(target=server.serve_forever,daemon=True).start()
    for thread in threads:thread.start()
    print('GGWave service started',flush=True)
    stop.wait()
    http.shutdown();unix.shutdown()
    for thread in threads:thread.join(timeout=25)
    service.save();args.socket.unlink(missing_ok=True)

if __name__=='__main__':main()
