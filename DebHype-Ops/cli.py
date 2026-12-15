"""Headless Rover Ops: status, live terminal console, audio messages and guarded robot commands."""
import argparse
import base64
import curses
import json
import math
from pathlib import Path
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from settings import load_config, ssh_options, target
BASE='http://127.0.0.1:9475'
ROOT=Path(__file__).resolve().parent
CONFIG=load_config(ROOT)


def safe(text):
    return ''.join(c if c=='\n' or unicodedata.category(c) not in ('Cc','Cf','Cs') else '�' for c in str(text))


def state():
    try:
        with urllib.request.urlopen(BASE+'/api/state',timeout=6) as response:return json.load(response)
    except (OSError,ValueError) as error:
        raise RuntimeError('Workstation service unavailable. Check: systemctl --user status rover-ops') from error


def companion_request(path, payload=None):
    snapshot=state()
    if payload is None:
        try:
            with urllib.request.urlopen(BASE+path,timeout=6) as response:return json.load(response)
        except (OSError,ValueError) as error:
            raise RuntimeError('Companion API unavailable') from error
    request=urllib.request.Request(BASE+path,data=json.dumps(payload).encode(),headers={
        'Content-Type':'application/json','Origin':BASE,'X-CSRF-Token':snapshot['csrf_token']})
    try:
        with urllib.request.urlopen(request,timeout=6) as response:return json.load(response)
    except urllib.error.HTTPError as error:
        try:message=json.load(error).get('error','Companion request refused')
        except (ValueError,AttributeError):message='Companion request refused'
        raise RuntimeError(message) from error
    except OSError as error:
        raise RuntimeError('Companion result unconfirmed; inspect rover-ops companion status before retrying') from error


def send(text,target='station',mode='fast'):
    if not text.strip() or len(text.encode('utf-8'))>120:raise ValueError('Enter 1–120 UTF-8 bytes of text')
    snapshot=state()
    request=urllib.request.Request(BASE+'/api/send',data=json.dumps({'text':text,'target':target,'mode':mode}).encode(),headers={
        'Content-Type':'application/json','Origin':BASE,'X-CSRF-Token':snapshot['csrf_token']})
    try:
        with urllib.request.urlopen(request,timeout=30) as response:result=json.load(response)
    except urllib.error.HTTPError as error:
        try:message=json.load(error).get('error','Send result unavailable')
        except (ValueError,AttributeError):message='Send result unavailable'
        raise RuntimeError(message+'. Check history before retrying.') from error
    except OSError as error:raise RuntimeError('Send result unconfirmed. Check history before retrying.') from error
    if not result.get('queued'):raise RuntimeError('Queue acknowledgement missing; check history before retrying')
    return result['message_id']


def rows(snapshot,target='all',limit=20):
    result=[]
    for device,data in [('station',snapshot.get('station',{})),('rover',snapshot.get('rover',{}).get('audio',{}))]:
        if target not in ('all',device):continue
        for message in data.get('recent_messages',[]):result.append({'device':device,**message})
    return sorted(result,key=lambda m:m.get('updated_at',0),reverse=True)[:limit]


def number(n,unit='',digits=1):
    return f'{n:.{digits}f}{unit}' if type(n) in (int,float) and math.isfinite(n) else '—'


def status_lines(d):
    s=d.get('station',{});r=d.get('rover',{});m=r.get('mesh',{});t=s.get('totals',{});stock=d.get('stock',{})
    return ['ROVER OPS / DebHype',
      'Station audio: '+str(s.get('state','Unavailable'))+f"  |  RX {t.get('received',0)}  TX {t.get('sent',0)}  Queued {s.get('queue_depth',0)}  Failed {t.get('failed',0)}",
      'Rover SSH: '+('Connected' if r.get('connected') else 'Unavailable')+'  |  Rover audio: '+str(r.get('audio',{}).get('state','Unavailable')),
      'Battery: '+number(stock.get('voltage'),' V',2)+'  |  Ambient: '+number(m.get('temperature'),' °C')+'  |  Humidity: '+number(m.get('humidity'),'%')+'  |  Pressure: '+number(m.get('pressure'),' hPa'),
      'GNSS: '+(number(m.get('latitude'),'',5)+', '+number(m.get('longitude'),'',5) if m.get('position_fresh') else 'No fresh internal position')+'  |  Satellites: '+number(m.get('satellites'),'',0),
      'Joystick: '+d.get('joystick',{}).get('state','Unavailable')+' · '+d.get('joystick',{}).get('mode','—')+' | Rover guard: '+d.get('manual',{}).get('guard_mode','No live link')]


def joystick_state():
    with urllib.request.urlopen(BASE+'/api/joystick',timeout=2) as response:
        return json.load(response)


def joystick_lines(d):
    m=d.get('manual',{})
    return [
        'JOYSTICK / '+('ROVER GUARD '+m.get('guard_mode','UNCONFIRMED') if m.get('connected') else 'NO CONFIRMED LIVE LINK'),
        'Rover: '+m.get('reason','Rehearsal only')+' | Owner: '+m.get('owner','—'),
        'Last guard command: '+str(m.get('last_output','Unavailable'))+' (not measured wheel speed)',
        'State: '+d.get('state','Unavailable')+'  |  Mode: '+d.get('mode','—'),
        d.get('reason','Input unavailable'),
        'Preview travel: '+number(d.get('forward_preview_mps'),' m/s',3)+
        '  |  Turn: '+number(d.get('yaw_preview_rad_s'),' rad/s',3),
        'Preview camera: right '+number(d.get('camera_right_preview'),'',2)+
        '  up '+number(d.get('camera_up_preview'),'',2),
        'Raw axes: '+str(d.get('axes',[])),
        'Pressed buttons (zero-based): '+str([i for i,v in enumerate(d.get('buttons',[])) if v]),
        'Throttle is observed only; it has no assigned function.',
        '',
        'Center for 1 second, release trigger, then CENTER THUMB = Ready.',
        'Hold TRIGGER, then stick forward/back = travel; TWIST = turn.',
        'TOP LEFT = Stop (live when connected). TOP RIGHT = Drive/Camera (neutral only).',
        'Camera rehearsal: hold trigger; stick left/right = pan, forward/back = tilt.',
        'Release trigger or change mode: Ready required again.',
        'Ready never arms the rover. Live driving requires a separate explicit arm.',
        'q Return to Ops; input service continues without a desktop.',
    ]


def manual_action(payload):
    snapshot=state()
    request=urllib.request.Request(BASE+'/api/manual',data=json.dumps(payload).encode(),headers={
        'Content-Type':'application/json','Origin':BASE,'X-CSRF-Token':snapshot['csrf_token']})
    try:
        with urllib.request.urlopen(request,timeout=4) as response:return json.load(response)
    except urllib.error.HTTPError as error:
        try:message=json.load(error).get('error','Request refused')
        except ValueError:message='Request refused'
        raise RuntimeError(message) from error
    except OSError as error:raise RuntimeError('Result unconfirmed; inspect joystick --json before retrying') from error


def joystick_terminal(screen):
    screen.timeout(100)
    try:curses.curs_set(0)
    except curses.error:pass
    while True:
        try:lines=joystick_lines(joystick_state())
        except (OSError,ValueError):lines=['JOYSTICK REHEARSAL / NO ROVER OUTPUT','Input unavailable; preview disabled','q Return']
        screen.erase();height,width=screen.getmaxyx()
        for y,line in enumerate(lines[:max(0,height-1)]):
            try:screen.addnstr(y,0,safe(line),max(0,width-1),curses.A_BOLD if y==0 else 0)
            except curses.error:pass
        screen.refresh()
        if screen.getch() in (ord('q'),ord('Q')):return


def message_lines(d,target='all',limit=20):
    lines=[]
    for m in rows(d,target,limit):
        when=time.strftime('%H:%M:%S',time.localtime(m.get('updated_at',0)))
        body=safe(m.get('text','')).replace('\n',' / ')
        if any(unicodedata.category(c) in ('Cc','Cf','Cs') and c!='\n' for c in m.get('text','')) or '\ufffd' in body:body='[unverified non-text payload]'
        lines.append(f"{when} {m['device']:7} {m.get('direction','?'):2} {m.get('status','?'):12} {body}")
    return lines


def wait_sent(identity,target,timeout):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        d=state();message=next((m for m in rows(d,target) if m.get('id')==identity),None)
        if message and message.get('status') in ('sent','failed'):
            if message['status']=='failed':raise RuntimeError('Transmission failed: '+message.get('error','Unknown error'))
            return 'Sent · local audio playback confirmed (remote acknowledgement not implied)'
        time.sleep(1)
    raise RuntimeError('Still unconfirmed; use rover-ops messages before retrying')


def robot(action,speed=0.5):
    aliases={'new-map':'new_map','clear-hold':'clear_hold'};action=aliases.get(action,action)
    if action not in ('status','stop','save','prepare','new_map','explore','control','clear_hold'):raise ValueError('Unknown robot operation')
    payload={'forward_mps':speed} if action=='new_map' else {}
    encoded=base64.b64encode(json.dumps(payload).encode()).decode()
    args=['ssh','-T','-i',CONFIG['ssh_key_path'],*ssh_options(CONFIG),target(CONFIG),'python3 - '+action+' '+encoded]
    p=subprocess.run(args,input=(ROOT/'rover_control.py').read_text(),text=True,capture_output=True,timeout=660)
    try:result=json.loads(p.stdout)
    except ValueError:raise RuntimeError('Robot operation result unconfirmed; inspect rover status before retrying')
    if p.returncode or result.get('ok') is not True:raise RuntimeError(result.get('message','Robot request failed'))
    return result


def terminal(screen):
    screen.timeout(250)
    try:curses.curs_set(0)
    except curses.error:pass
    snapshot=None;notice='';updated=0;target='station'
    def draw(y,x,text,attribute=0):
        height,width=screen.getmaxyx()
        if y<height and x<width:
            try:screen.addnstr(y,x,safe(text).replace('\n',' '),max(0,width-x-1),attribute)
            except curses.error:pass
    def prompt(label):
        height,width=screen.getmaxyx();screen.timeout(-1)
        try:
            curses.echo();curses.curs_set(1);screen.move(height-2,0);screen.clrtoeol();draw(height-2,0,label)
            text=screen.getstr(height-2,min(len(label),max(0,width-2)),512).decode('utf-8');return text
        finally:
            curses.noecho();screen.timeout(250)
            try:curses.curs_set(0)
            except curses.error:pass
    while True:
        if time.monotonic()-updated>=3:
            try:snapshot=state();notice='' if notice.startswith('Service unavailable') else notice
            except RuntimeError as error:snapshot=None;notice='Service unavailable: '+str(error)
            updated=time.monotonic()
        screen.erase();height,width=screen.getmaxyx()
        if height<14 or width<60:
            draw(0,0,'Increase terminal to at least 60 columns × 14 rows, or press q.');screen.refresh()
            if screen.getch() in (ord('q'),ord('Q')):return
            continue
        lines=status_lines(snapshot) if snapshot else ['ROVER OPS / DebHype','Waiting for workstation service']
        for y,line in enumerate(lines):draw(y,0,line,curses.A_BOLD if y==0 else 0)
        draw(7,0,'RECENT MESSAGES',curses.A_BOLD)
        for y,line in enumerate(message_lines(snapshot,limit=max(1,height-13)) if snapshot else [],8):draw(y,0,line)
        draw(height-4,0,notice)
        draw(height-3,0,'Transmit from: '+('DebHype speaker' if target=='station' else 'Rover speaker'))
        draw(height-1,0,'s Send   t Transmitter   j Joystick rehearsal   r Refresh   q Quit',curses.A_REVERSE)
        screen.refresh();key=screen.getch()
        if key in (ord('q'),ord('Q')):return
        if key==ord('t'):target='rover' if target=='station' else 'station'
        if key==ord('r'):updated=0
        if key==ord('j'):joystick_terminal(screen);screen.timeout(250);updated=0
        if key==ord('s'):
            try:
                text=prompt('Message (blank cancels): ')
                if text.strip():notice='Queued '+send(text,target)+' · check history for confirmation';updated=0
            except (RuntimeError,ValueError,UnicodeDecodeError) as error:notice=str(error)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command')
    status=sub.add_parser('status');status.add_argument('--json',action='store_true')
    sub.add_parser('console',help='Interactive terminal dashboard; no desktop required')
    sub.add_parser('watch',help='Continuously print telemetry and recent messages')
    joystick=sub.add_parser('joystick',help='Headless joystick status and explicit live connection controls')
    joystick.add_argument('action',nargs='?',default='watch',choices=['watch','connect','disconnect','arm','stop'])
    joystick.add_argument('--json',action='store_true',help='One input snapshot, then exit')
    joystick.add_argument('--confirm',action='store_true')
    joystick.add_argument('--lead-clear',action='store_true')
    setup=joystick.add_mutually_exclusive_group()
    setup.add_argument('--wheels-up',action='store_true')
    setup.add_argument('--floor-clear',action='store_true')
    messages=sub.add_parser('messages');messages.add_argument('--device',choices=['all','station','rover'],default='all');messages.add_argument('--limit',type=int,default=20)
    sender=sub.add_parser('send');sender.add_argument('text');sender.add_argument('--from',dest='target',choices=['station','rover'],default='station');sender.add_argument('--mode',choices=['normal','fast','fastest'],default='fast');sender.add_argument('--wait',action='store_true');sender.add_argument('--timeout',type=int,default=40)
    commands=sub.add_parser('robot',help='Existing guarded operations; explicit commands only')
    commands.add_argument('action',choices=['status','stop','save','prepare','new-map','explore','control','clear-hold']);commands.add_argument('--confirm',action='store_true');commands.add_argument('--lead-clear',action='store_true');commands.add_argument('--speed',type=float,default=0.5)
    companion=sub.add_parser('companion',help='Read-only rover-profile onboarding; never grants motion authority')
    companion.add_argument('action',choices=['profiles','status','select','trust','inspect','probe'])
    companion.add_argument('profile_id',nargs='?')
    companion.add_argument('--confirm',action='store_true',help='Required when recording manual host-key verification')
    args=parser.parse_args();command=args.command or ('console' if sys.stdin.isatty() else 'status')
    try:
        if command=='console':
            if not sys.stdin.isatty() or not sys.stdout.isatty():raise ValueError('Interactive console needs a terminal; connect with ssh -t, or use rover-ops status')
            curses.wrapper(terminal)
        elif command=='status':
            d=state();d.pop('csrf_token',None)
            print(json.dumps(d,indent=2,ensure_ascii=False) if getattr(args,'json',False) else '\n'.join(safe(line) for line in status_lines(d)))
        elif command=='joystick':
            if args.action!='watch':
                if args.json:raise ValueError('--json is for the read-only joystick snapshot')
                if args.action=='arm' and not (args.confirm and args.lead_clear and (args.wheels_up or args.floor_clear)):
                    raise ValueError('Arm requires --confirm --lead-clear and either --wheels-up or --floor-clear; do not arm before the physical test is ready')
                payload={'action':args.action}
                if args.action=='arm':payload.update(confirm=True,lead_clear=True,test_setup='wheels-up' if args.wheels_up else 'floor-clear')
                print(json.dumps(manual_action(payload),indent=2))
            elif args.json:print(json.dumps(joystick_state(),indent=2))
            else:
                if not sys.stdin.isatty() or not sys.stdout.isatty():raise ValueError('Use a terminal, or rover-ops joystick --json for a snapshot')
                curses.wrapper(joystick_terminal)
        elif command=='messages':print('\n'.join(message_lines(state(),args.device,max(1,min(40,args.limit)))) or 'No messages yet')
        elif command=='watch':
            while True:
                d=state();print('\n'.join(safe(line) for line in status_lines(d))+ '\n'+ '\n'.join(message_lines(d,limit=5))+'\n',flush=True);time.sleep(5)
        elif command=='send':
            identity=send(args.text,args.target,args.mode);print('Queued: '+identity,flush=True)
            if args.wait:print(wait_sent(identity,args.target,max(1,min(120,args.timeout))))
        elif command=='robot':
            if not math.isfinite(args.speed) or not 0.10<=args.speed<=1.30:raise ValueError('Speed must be between 0.10 and 1.30 m/s')
            if args.action in ('prepare','new-map','explore','clear-hold') and not args.lead_clear:raise ValueError('Confirm supply disconnected and power lead clear with --lead-clear')
            if args.action in ('prepare','new-map','explore','control','clear-hold') and not args.confirm:raise ValueError('Review this robot operation, then repeat with --confirm to request it explicitly')
            print(json.dumps(robot(args.action,args.speed),indent=2,ensure_ascii=False))
        elif command=='companion':
            if args.action=='profiles':result=companion_request('/api/v1/profiles')
            elif args.action=='status':result=companion_request('/api/v1/onboarding')
            elif args.action=='select':
                if not args.profile_id:raise ValueError('Select requires a reviewed profile id; use rover-ops companion profiles')
                result=companion_request('/api/v1/onboarding',{'action':'select_profile','profile_id':args.profile_id})
            elif args.action=='trust':
                if not args.confirm:raise ValueError('Trust records manual host-key verification; repeat with --confirm after checking the pinned fingerprint')
                result=companion_request('/api/v1/onboarding',{'action':'advance','target':'trusted'})
            elif args.action=='inspect':result=companion_request('/api/v1/onboarding',{'action':'advance','target':'inspected'})
            else:result=companion_request('/api/v1/probe',{'action':'inspect'})
            print(json.dumps(result,indent=2,ensure_ascii=False))
    except KeyboardInterrupt:return
    except (RuntimeError,ValueError,OSError,subprocess.TimeoutExpired,curses.error) as error:parser.exit(1,safe(str(error))+'\n')

if __name__=='__main__':main()
