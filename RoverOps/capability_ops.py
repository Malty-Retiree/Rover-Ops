"""Read capability telemetry and enqueue audio through the existing local service."""
import json
import math
import socket
import time
from pathlib import Path


def capability_socket(request):
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.settimeout(5);client.connect('/run/rover-ggwave/control.sock')
            client.sendall(json.dumps(request).encode()+b'\n')
            raw=client.makefile('rb').readline(1_000_001)
        if len(raw)>1_000_000:raise RuntimeError('Audio response too large')
        result=json.loads(raw)
        if not isinstance(result,dict):raise RuntimeError('Incomplete audio response')
        if 'error' in result:raise RuntimeError(str(result['error']))
        return result
    except (OSError,ValueError) as error:
        raise RuntimeError('GGWave service unavailable: '+str(error)) from error


def capability_age(stamp,now):
    return max(0,now-stamp) if isinstance(stamp,(int,float)) and math.isfinite(stamp) and 946684800<=stamp<=now+5 else None


def capability_status():
    now=time.time();audio={'available':False,'state':'Unavailable'}
    try:
        audio=capability_socket({'action':'status'})
        audio.pop('events',None)
        age=capability_age(audio.get('capture_at'),now)
        audio['available']=audio.get('listening') is True and age is not None and age<3
        audio['last_rx_age']=capability_age(audio.get('last_rx_at'),now)
        audio['last_tx_age']=capability_age(audio.get('last_tx_at'),now)
    except RuntimeError as error:audio['error']=str(error)
    mesh={'connected':False}
    try:
        data=json.loads((Path.home()/'.local/state/rover-meshtastic/latest.json').read_text())
        heartbeat=capability_age(data.get('updated_at'),now)
        live=data.get('connected') is True and heartbeat is not None and heartbeat<20
        mesh['connected']=live
        records=list(data.get('metrics',{}).values())
        def own(kind):
            return next((r for r in records if r.get('kind')==kind and r.get('is_local') is True and r.get('node_id')==data.get('local_node_id')), {})
        def fresh(record):
            age=capability_age(record.get('source_time'),now)
            return live and age is not None and age<=120
        def copy(record,fields):
            if fresh(record):
                for source,target in fields.items():
                    value=record.get('values',{}).get(source)
                    if type(value) in (int,float) and math.isfinite(value):mesh[target]=value
        env=own('environmentMetrics');position=own('position');device=own('deviceMetrics')
        mesh['environment_age']=capability_age(env.get('source_time'),now)
        mesh['position_age']=capability_age(position.get('source_time'),now)
        copy(env,{'temperature':'temperature','relativeHumidity':'humidity','barometricPressure':'pressure'})
        copy(device,{'channelUtilization':'channel_utilization','airUtilTx':'transmit_airtime'})
        p=position.get('values',{})
        internal=p.get('locationSource') in ('LOC_INTERNAL',2) and data.get('node',{}).get('fixed_position') is False
        if internal:
            copy(position,{'satsInView':'satellites','pdop':'pdop','latitude':'latitude','longitude':'longitude'})
        mesh['position_fresh']=fresh(position) and internal and all(type(p.get(k)) in (int,float) and math.isfinite(p[k]) and abs(p[k])<=limit for k,limit in [('latitude',90),('longitude',180)])
        if not mesh['position_fresh']:
            mesh.pop('latitude',None);mesh.pop('longitude',None)
    except (OSError,ValueError,TypeError,AttributeError):pass
    return {'audio':audio,'mesh':mesh,'checked_at':now}


def capability_perform(action,payload):
    if not isinstance(payload,dict):raise ValueError('Invalid capability request')
    if action=='capability_status':
        if payload:raise ValueError('Unexpected status parameters')
        return capability_status()
    if action!='ggwave_send':raise ValueError('Unknown capability operation')
    if set(payload)!={'text','mode'}:raise ValueError('Unexpected send parameters')
    text=payload['text'];mode=payload['mode']
    if not isinstance(text,str) or not text.strip():raise ValueError('Enter a message')
    if len(text.encode('utf-8'))>120:raise ValueError('Message must be at most 120 UTF-8 bytes')
    if mode not in ('normal','fast','fastest'):raise ValueError('Invalid GGWave mode')
    result=capability_socket({'action':'send','text':text,'mode':mode})
    if result.get('queued') is not True or not isinstance(result.get('message_id'),str):
        raise RuntimeError('Send result unconfirmed. Check message history before retrying.')
    return {**result,'message':'Message queued for audio transmission'}
