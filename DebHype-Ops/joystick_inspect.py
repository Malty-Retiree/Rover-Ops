"""Read-only Saitek identification. No motor/network APIs, grabs or calibration writes."""
import argparse,array,fcntl,json,os,select,signal,struct,sys,time
from pathlib import Path

AXES={0:'ABS_X',1:'ABS_Y',2:'ABS_Z',3:'ABS_RX',4:'ABS_RY',5:'ABS_RZ',16:'ABS_HAT0X',17:'ABS_HAT0Y'}
BUTTONS={288:'BTN_TRIGGER',289:'BTN_THUMB',290:'BTN_THUMB2',291:'BTN_TOP',292:'BTN_TOP2',293:'BTN_PINKIE'}

def metadata(device):
    name=array.array('B',[0]*128);axes=array.array('B',[0]);buttons=array.array('B',[0]);amap=array.array('B',[0]*64);bmap=array.array('H',[0]*512)
    for request,buffer in [(0x80806a13,name),(0x80016a11,axes),(0x80016a12,buttons),(0x80406a32,amap),(0x84006a34,bmap)]:fcntl.ioctl(device,request,buffer,True)
    label=bytes(name).split(b'\0')[0].decode()
    if label!='Saitek ST290 Pro':raise RuntimeError('Unexpected joystick; identification refused: '+label)
    return {'name':label,'axis_count':axes[0],'button_count':buttons[0],
      'axis_codes':[{'index':i,'code':code,'name':AXES.get(code,str(code))} for i,code in enumerate(amap[:axes[0]])],
      'button_codes':[{'index':i,'code':code,'name':BUTTONS.get(code,str(code))} for i,code in enumerate(bmap[:buttons[0]])]}

class Phase:
    def __init__(self,name,axes,buttons):
        self.name=name;self.started=time.monotonic();self.axes={k:{'start':v,'end':v,'min':v,'max':v,'events':0} for k,v in axes.items()}
        self.buttons={k:{'start':v,'end':v,'presses':0,'releases':0} for k,v in buttons.items()}
    def event(self,kind,index,value):
        if kind==2:
            record=self.axes.setdefault(index,{'start':value,'end':value,'min':value,'max':value,'events':0})
            record.update(end=value,min=min(record['min'],value),max=max(record['max'],value),events=record['events']+1)
        elif kind==1:
            record=self.buttons.setdefault(index,{'start':value,'end':value,'presses':0,'releases':0})
            if value!=record['end']:record['presses' if value else 'releases']+=1
            record['end']=value
    def report(self):return {'phase':self.name,'seconds':round(time.monotonic()-self.started,2),'axes':self.axes,'buttons':self.buttons}

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--device',default='/dev/input/by-id/usb-06a3_Saitek_ST290_Pro-joystick');parser.add_argument('--duration',type=int,default=1200);args=parser.parse_args()
    stop=False
    def end(*_):nonlocal stop;stop=True
    signal.signal(signal.SIGTERM,end);signal.signal(signal.SIGINT,end)
    def emit(value):print('JOYSTICK '+json.dumps(value),flush=True)
    with open(args.device,'rb',buffering=0) as device:
        info=metadata(device);info.update(stable_path=args.device,resolved_path=str(Path(args.device).resolve()),read_only=True);emit({'identity':info})
        os.set_blocking(device.fileno(),False);axes={};buttons={};phase=None;started=time.monotonic();last_heartbeat=started;ready=False;pending=b''
        while not stop and time.monotonic()-started<args.duration:
            if not ready and time.monotonic()-started>1:emit({'ready':True,'axes':axes,'buttons':buttons});ready=True
            readers,_,_=select.select([device,sys.stdin],[],[],0.25)
            for reader in readers:
                if reader is sys.stdin:
                    line=sys.stdin.readline()
                    if not line:stop=True;break
                    try:
                        command=json.loads(line)
                        if command.get('command')=='phase':
                            if phase:emit(phase.report())
                            phase=Phase(command['name'],axes,buttons);emit({'phase_started':phase.name,'axes':axes,'buttons':buttons})
                        elif command.get('command')=='finish':
                            if phase:emit(phase.report());phase=None
                        elif command.get('command')=='snapshot':emit({'axes':axes,'buttons':buttons})
                        elif command.get('command')=='quit':stop=True
                        else:emit({'error':'Unknown observer command'})
                    except (ValueError,KeyError):emit({'error':'Malformed observer command'})
                else:
                    try:data=device.read(4096)
                    except BlockingIOError:continue
                    if not data:raise RuntimeError('Joystick disconnected; observer stopped')
                    pending+=data
                    while len(pending)>=8:
                        packet,pending=pending[:8],pending[8:];stamp,value,kind,index=struct.unpack('<IhBB',packet);initial=bool(kind&128);kind&=127
                        if kind==2:axes[index]=value
                        elif kind==1:buttons[index]=value
                        if phase and not initial:phase.event(kind,index,value)
            if time.monotonic()-last_heartbeat>=30:
                emit({'observing':phase.name if phase else 'idle','axes':axes,'buttons':buttons});last_heartbeat=time.monotonic()
        if phase:emit(phase.report())
        emit({'stopped':True,'axes':axes,'buttons':buttons})
if __name__=='__main__':main()
