"""DebHype-local Robot Ops console. SSH carries rover audio requests; no raw audio is saved."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import array,base64,json,math,os,secrets,signal,socket,subprocess,threading,time,urllib.parse
from pathlib import Path
from audio_service import AudioService
from joystick_service import JoystickService
from manual_link import ManualLink
from onboarding import Onboarding, connection_plan
from pairing import PairingStore
from probe import assess
from profiles import all_profiles, get_profile, public_profile
from settings import camera_url, load_config, save_connection, ssh_options, target
ROOT=Path(__file__).resolve().parent
PRODUCT_VERSION=(ROOT/'VERSION').read_text().strip() if (ROOT/'VERSION').is_file() else '0.10.0'
os.umask(0o077)
# Production keeps state in the operator account. Tests and development previews
# may supply an isolated, explicitly named state directory instead.
DATA=Path(os.environ.get('ROVER_OPS_STATE_DIR',str(Path.home()/'.local/state/rover-ops'))).expanduser();DATA.mkdir(parents=True,exist_ok=True)
SPOOL=DATA/'sounds';SPOOL.mkdir(exist_ok=True)
onboarding=Onboarding(DATA/'onboarding.json')
pairings=PairingStore(DATA/'pairings.json')
STOP=threading.Event();TOKEN=secrets.token_urlsafe(32)
joystick=JoystickService(STOP)
manual=ManualLink(STOP,joystick)
config=load_config(ROOT)
audio=AudioService(DATA,SPOOL,STOP,capture_device=config['capture_device'],playback_device=config['playback_device'],factory_url=None)
stock={'updated_at':0};stock_socket=None
lock=threading.RLock();rover={'connected':False,'error':'Connecting to rover','checked_at':0};sending=False

def ssh(action,payload=None):
    encoded=base64.b64encode(json.dumps(payload or {}).encode()).decode()
    command=['ssh','-T','-i',config['ssh_key_path'],*ssh_options(config),target(config),'python3 - '+action+' '+encoded]
    p=subprocess.run(command,input=(ROOT/'rover_control.py').read_text(),text=True,capture_output=True,timeout=20)
    if p.returncode:raise RuntimeError('Rover connection failed; check message history before retrying a send')
    result=json.loads(p.stdout)
    if result.get('ok') is not True:raise RuntimeError(result.get('message','Rover request failed'))
    return result

def read_rover():
    global rover
    while not STOP.is_set():
        try:
            result={**ssh('capability_status'),'operations':ssh('status'),
                    'connected':True,'checked_at':time.time()}
        except Exception as error:result={'connected':False,'error':str(error)[:250],'checked_at':time.time()}
        with lock:rover=result
        STOP.wait(5)

def stock_reader():
    global stock,stock_socket
    import websocket
    while not STOP.is_set():
        try:
            stock_socket=websocket.create_connection('ws://'+config['rover_host']+':'+str(config['factory_camera_port'])+'/socket.io/?EIO=4&transport=websocket',timeout=8,suppress_origin=True)
            while not STOP.is_set():
                packet=stock_socket.recv()
                if not packet:break
                if packet.startswith('0'):stock_socket.send('40/ctrl,')
                elif packet=='2':stock_socket.send('3')
                elif packet.startswith('42/ctrl,'):
                    event,data=json.loads(packet[8:])
                    if event=='update':
                        def number(key,scale=1):
                            value=data.get(str(key),data.get(key))
                            try:value=float(value)/scale
                            except (TypeError,ValueError):return None
                            return value if math.isfinite(value) else None
                        with lock:stock={'updated_at':time.time(),'voltage':number(112,100),'cpu_temperature':number(107),'cpu_percent':number(106)}
        except Exception:pass
        finally:
            if stock_socket:stock_socket.close();stock_socket=None
        STOP.wait(5)

def joystick_status():
    m=manual.snapshot()
    enabled=m.get('manual_armed') if m.get('connected') else None
    return {**joystick.snapshot(),'manual':m,'motor_output_enabled':enabled,'preview_only':enabled is not True}

def onboarding_status():
    """Configuration progress is descriptive only; it never grants control."""
    flow=onboarding.read()
    profile=None
    if flow['profile_id'] is not None:
        profile=public_profile(get_profile(flow['profile_id']))
    return {**flow,'profile':profile}

def onboarding_plan():
    flow = onboarding.read()
    if flow['profile_id'] is None:
        return {'profile_id': None, 'steps': [], 'note': 'Select a reviewed rover profile to generate a local connection plan.'}
    return connection_plan(get_profile(flow['profile_id']), config)

def status():
    with lock:r=dict(rover)
    if time.time()-r.get('checked_at',0)>15:r['connected']=False
    devices=[]
    for p in Path('/sys/class/input').glob('js*/device/name'):
        try:devices.append(p.read_text().strip())
        except OSError:pass
    return {'api_version':'v1','station':audio.snapshot(),'rover':r,'joysticks':devices,'joystick':joystick_status(),'manual':manual.snapshot(),'stock':stock if time.time()-stock.get('updated_at',0)<15 else {},'csrf_token':TOKEN,'station_name':'DebHype','product_version':PRODUCT_VERSION,'station_connection':{'rover_host':config['rover_host'],'rover_user':config['rover_user']},'camera_url':camera_url(config),'onboarding':onboarding_status(),'updated_at':time.time()}

class Handler(BaseHTTPRequestHandler):
    def authorized(self):
        hostname=urllib.parse.urlsplit('http://'+self.headers.get('Host','')).hostname
        return hostname in ('127.0.0.1','localhost','::1')
    def reply(self,value,code=200):
        payload=json.dumps(value,ensure_ascii=False).encode();self.send_response(code)
        self.send_header('Content-Type','application/json');self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
    def do_GET(self):
        if not self.authorized():self.send_error(403);return
        if self.path in ('/api/state','/api/v1/state'):self.reply(status());return
        if self.path=='/api/health':self.reply({'ok':True,'service':'rover-ops','product_version':PRODUCT_VERSION,'updated_at':time.time()});return
        if self.path=='/api/joystick':self.reply(joystick_status());return
        if self.path=='/api/v1/profiles':self.reply({'profiles':[public_profile(profile) for profile in all_profiles()]});return
        if self.path=='/api/v1/onboarding':self.reply(onboarding_status());return
        if self.path=='/api/v1/onboarding/plan':self.reply(onboarding_plan());return
        if self.path=='/api/v1/pairings':self.reply({'station':pairings.station(),'devices':pairings.devices()});return
        if self.path not in ('/','/app.js','/style.css','/companion.html','/companion.js'):self.send_error(404);return
        file='index.html' if self.path=='/' else self.path[1:]
        payload=(ROOT/file).read_bytes().replace(b'__CSRF_TOKEN__',TOKEN.encode())
        self.send_response(200);self.send_header('Content-Type',{'index.html':'text/html; charset=utf-8','companion.html':'text/html; charset=utf-8','app.js':'application/javascript','companion.js':'application/javascript','style.css':'text/css'}[file])
        self.send_header('Cache-Control','no-store');self.send_header('X-Frame-Options','DENY');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
    def do_POST(self):
        global config
        if not self.authorized() or self.headers.get('X-CSRF-Token')!=TOKEN:self.send_error(403);return
        if self.headers.get('Origin')!='http://'+self.headers.get('Host'):self.send_error(403);return
        if self.path not in ('/api/send','/api/manual','/api/robot','/api/station','/api/v1/onboarding','/api/v1/probe','/api/v1/pairings'):self.send_error(404);return
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=4096:raise ValueError('Invalid request size')
            if self.headers.get_content_type()!='application/json':raise ValueError('JSON required')
            request=json.loads(self.rfile.read(n))
            if self.path=='/api/v1/pairings':
                action=request.get('action')
                if action=='begin' and set(request)=={'action','client_name'}:
                    self.reply(pairings.begin(request['client_name']));return
                if action=='complete' and set(request)=={'action','pairing_id','code','client_name','client_public_key'}:
                    self.reply(pairings.complete(request['pairing_id'],request['code'],request['client_name'],request['client_public_key']));return
                if action=='revoke' and set(request)=={'action','device_id'}:
                    self.reply(pairings.revoke(request['device_id']));return
                raise ValueError('Invalid local pairing request')
            if self.path=='/api/v1/probe':
                if request != {'action':'inspect'}:raise ValueError('Invalid read-only inspection request')
                flow=onboarding.read()
                if flow['profile_id'] is None:raise ValueError('Select a reviewed rover profile before inspection')
                assessment=assess(get_profile(flow['profile_id']),ssh('inspect'))
                with lock:onboarding.record_probe(assessment)
                self.reply(assessment)
                return
            if self.path=='/api/v1/onboarding':
                action=request.get('action')
                if action=='select_profile' and set(request)=={'action','profile_id'}:
                    with lock: value=onboarding.select_profile(request['profile_id'])
                    self.reply({**value,'profile':public_profile(get_profile(value['profile_id']))})
                    return
                if action=='advance' and set(request)=={'action','target'}:
                    with lock:
                        pinned=Path(config['known_hosts_path']).is_file() and Path(config['known_hosts_path']).stat().st_size>0
                        value=onboarding.advance(request['target'],host_key_pinned=pinned,rover_connected=bool(rover.get('connected')))
                    self.reply({**value,'profile':public_profile(get_profile(value['profile_id']))})
                    return
                raise ValueError('Invalid onboarding request')
            if self.path=='/api/manual':self.reply(manual.action(request));return
            if self.path=='/api/station':
                if request.get('action')!='connection' or set(request)!={'action','rover_host','rover_user'}:
                    raise ValueError('Enter a rover address and Linux account')
                updated=save_connection(ROOT,request['rover_host'],request['rover_user'])
                manual.reconfigure(updated)
                config=updated
                self.reply({'message':'Station connection saved. Checking the rover is read-only; no drive link was opened.','camera_url':camera_url(config)})
                return
            if self.path=='/api/robot':
                action=request.get('action')
                if action not in ('status','stop','save','new_map','control','lights','camera_start'):
                    raise ValueError('Unknown rover operation')
                if action in ('new_map','control') and request.get('confirm') is not True:
                    raise ValueError('Review the operation and confirm it explicitly')
                if action=='new_map' and request.get('lead_clear') is not True:
                    raise ValueError('Confirm the power lead is clear before starting mapping')
                payload={}
                if action=='new_map':
                    speed=request.get('forward_mps',0.10)
                    if isinstance(speed,bool) or not isinstance(speed,(int,float)) or not math.isfinite(speed) or not .10<=speed<=1.30:
                        raise ValueError('Forward speed must be between 0.10 and 1.30 m/s')
                    payload['forward_mps']=float(speed)
                if action=='lights':
                    chassis,head=request.get('chassis'),request.get('head')
                    if any(isinstance(v,bool) or not isinstance(v,int) or not 0<=v<=255 for v in (chassis,head)):
                        raise ValueError('Light intensities must be whole numbers from 0 to 255')
                    payload={'chassis':chassis,'head':head}
                self.reply(ssh(action,payload));return
            text=request.get('text');mode=request.get('mode','fast');target=request.get('target')
            from ggwave_store import validate_message
            validate_message(text,mode)
            if target=='station':
                if not audio.available:raise ValueError('Communications add-on is not installed on this station')
                result={'queued':True,'message_id':audio.store.enqueue(text,mode)}
            elif target=='rover':result=ssh('ggwave_send',{'text':text,'mode':mode})
            else:raise ValueError('Choose workstation or rover')
            self.reply(result)
        except ValueError as error:self.reply({'error':str(error)},400)
        except Exception as error:self.reply({'error':str(error)},503)
    def log_message(self,*_):pass

if __name__=='__main__':
    os.umask(0o077)
    server=ThreadingHTTPServer(('127.0.0.1',9475),Handler)
    def stop(*_):
        STOP.set()
        if stock_socket:stock_socket.close()
        threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    threads=[threading.Thread(target=f) for f in [audio.capture,audio.transmit,audio.heartbeat,read_rover,stock_reader,joystick.run,manual.run]]
    for t in threads:t.start()
    try:server.serve_forever()
    finally:
        STOP.set()
        for t in threads:t.join(timeout=25)
        audio.save()
