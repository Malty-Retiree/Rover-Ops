"""Persistent authenticated SSH connection to the rover's single motor guard.

Connecting only claims a DISARMED lease. Physical Ready never sends an arm RPC.
Only an explicit local operator action can enqueue arm, with setup confirmations.
"""
import json
from pathlib import Path
import queue
import select
import subprocess
import tempfile
import threading
import time
from settings import load_config, ssh_options, target


class ManualLink:
    def __init__(self, stop, joystick):
        self.stop, self.joystick = stop, joystick
        self.config = load_config()
        self.lock = threading.RLock()
        self.wanted = False
        self.process = None
        self.actions = queue.Queue(maxsize=4)
        self.report = {'connected': False, 'guard_mode': 'UNAVAILABLE',
                       'manual_armed': None, 'link_state': 'STANDBY',
                       'reason': 'Live connection off; rover output disabled'}
        self.updated = 0
        self.generation = 0

    def snapshot(self):
        with self.lock:
            report = dict(self.report)
            age = time.monotonic()-self.updated
            if report.get('connected') and age > .5:
                report.update(connected=False,guard_mode='UNCONFIRMED',manual_armed=None,
                              reason='Rover acknowledgement stale; manual lease expires on rover')
            return {**report, 'ack_age_seconds': age if self.updated else None}

    def reconfigure(self, config):
        """Accept a new station destination only while no rover lease exists."""
        with self.lock:
            if self.wanted or self.process is not None:
                raise ValueError('Disconnect the controller before changing rover connection settings')
            self.config = dict(config)

    def publish(self, report, generation):
        with self.lock:
            if not self.wanted or self.generation!=generation:return
            # No challenges, session secrets or SSH output enter the public status.
            fields = ('guard_mode','guard_reason','manual_armed','manual_reason','owner',
                      'lease_timeout_seconds','manual_forward_limit_mps','manual_yaw_limit_rad_s',
                      'bad_sources','charging_hold','last_output','test_transport')
            self.report = {k: report[k] for k in fields if k in report}
            self.report.update(connected=True,link_state='CONNECTED',reason=report.get('manual_reason',''))
            self.updated = time.monotonic()

    def action(self, request):
        if not isinstance(request,dict):raise ValueError('Object request required')
        op=request.get('action')
        if op not in ('connect','disconnect','arm','stop'):raise ValueError('Unknown manual action')
        with self.lock:
            if op=='connect':
                if self.wanted:return {'accepted':True,'message':'Connection already requested; never automatically arms'}
                self.wanted=True;self.generation+=1
                self.report={'connected':False,'guard_mode':'UNCONFIRMED','manual_armed':None,
                             'link_state':'CONNECTING','reason':'Connecting DISARMED; no automatic retry after a fault'}
                return {'accepted':True,'message':'Disarmed connection requested'}
            if op=='disconnect':
                self.wanted=False;self.generation+=1
                if self.process:self.process.terminate()
                self.report={'connected':False,'guard_mode':'UNCONFIRMED','manual_armed':None,
                             'link_state':'STANDBY','reason':'Disconnected; rover lease expires within 0.4 seconds'}
                return {'accepted':True,'message':'Disconnected; no automatic reconnect or rearm'}
            if not self.snapshot().get('connected'):raise ValueError('No confirmed rover manual connection')
            if op=='arm' and (request.get('confirm') is not True or request.get('lead_clear') is not True or request.get('test_setup') not in ('wheels-up','floor-clear')):
                raise ValueError('Explicit arm, lead-clear and test setup confirmations required')
            try:self.actions.put_nowait((self.generation,op,dict(request)))
            except queue.Full:raise ValueError('Manual action pending; inspect state before retrying')
            return {'accepted':True,'message':'Manual '+op+' queued once; check rover acknowledgement'}

    def exchange(self, process, request, generation):
        process.stdin.write(json.dumps(request,allow_nan=False).encode()+b'\n');process.stdin.flush()
        # SSH + docker exec can take longer than a control frame during startup.
        # Hello owns nothing; every claimed/armed exchange retains the short limit.
        reply=b'';end=time.monotonic()+(4 if request.get('op')=='hello' else .6)
        while time.monotonic()<end and not self.stop.is_set():
            with self.lock:
                if not self.wanted or self.generation!=generation:raise RuntimeError('Manual connection cancelled')
            readable,_,_=select.select([process.stdout],[],[],.05)
            if not readable:continue
            chunk=process.stdout.read(1)
            if not chunk:raise RuntimeError('Rover connection closed; inspect controller state')
            reply+=chunk
            if len(reply)>4096:raise ValueError('Oversize rover acknowledgement')
            if chunk==b'\n':
                result=json.loads(reply)
                if result.get('test_transport') is not False:
                    raise ValueError('Refusing unverified or fake motor transport for a live link')
                if result.get('ok') is not True:raise ValueError(result.get('error','Rover request refused'))
                return result
        raise RuntimeError('Rover acknowledgement timeout; explicit reconnect required')

    def run(self):
        while not self.stop.is_set():
            with self.lock:wanted,generation=self.wanted,self.generation
            if not wanted:
                self.stop.wait(.1);continue
            process=None
            try:
                command=['ssh','-T','-i',self.config['ssh_key_path'],*ssh_options(self.config),
                         '-o','ConnectTimeout=4','-o','ServerAliveInterval=1','-o','ServerAliveCountMax=1',
                         target(self.config),'python3 /home/ws/ugv_ws/rover_manual_connect.py']
                with tempfile.TemporaryFile() as errors:
                    process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,bufsize=0)
                    with self.lock:self.process=process
                    reply=self.exchange(process,{'op':'hello'},generation)
                    reply=self.exchange(process,{'op':'claim','challenge':reply['challenge']},generation)
                    session=reply['session'];sequence=0
                    self.publish(reply,generation)
                    while not self.stop.is_set():
                        with self.lock:
                            if not self.wanted or self.generation!=generation:break
                        j=self.joystick.snapshot()
                        if not j.get('connected') or j.get('input_age_seconds',1)>.15:
                            raise RuntimeError('Joystick input unavailable; explicit reconnect required')
                        sequence+=1
                        request={'op':'frame','session':session,'seq':sequence,'challenge':reply['challenge'],
                                 **{k:j[k] for k in ('axes','buttons','mode','state','input_age_seconds','reader_session','safety_epoch')}}
                        try:queued_generation,op,payload=self.actions.get_nowait()
                        except queue.Empty:op=None
                        if op and queued_generation==generation:
                            if op=='stop':request={'op':'stop'}
                            else:
                                request={'op':'arm','session':session,'seq':sequence,'challenge':reply['challenge'],
                                         'operator_confirm':payload['confirm'],'lead_clear':payload['lead_clear'],
                                         'test_setup':payload['test_setup']}
                        reply=self.exchange(process,request,generation)
                        self.publish(reply,generation)
                        self.stop.wait(.02)
            except (OSError,ValueError,KeyError,RuntimeError,subprocess.SubprocessError) as error:
                with self.lock:
                    if self.generation==generation:
                        self.wanted=False
                        self.report={'connected':False,'guard_mode':'UNCONFIRMED','manual_armed':None,
                                     'link_state':'FAULT','reason':str(error)[:180]}
            finally:
                if process:
                    try:
                        if process.stdin:process.stdin.close()
                    except OSError:pass
                    if process.poll() is None:process.terminate()
                    try:process.wait(timeout=1)
                    except subprocess.TimeoutExpired:process.kill();process.wait()
                    process.stdout.close()
                with self.lock:
                    if self.process is process:self.process=None
