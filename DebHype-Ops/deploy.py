import argparse,base64,json,os,shlex,subprocess
from pathlib import Path
r=Path(__file__).resolve().parent
names=['cli.py','server.py','joystick_service.py','manual_link.py','audio_service.py','ggwave_store.py','rover_control.py','settings.py','index.html','app.js','style.css','config.json','requirements-core.txt','requirements-communications.txt','rover-ops.service']
names.append('VERSION')
files={n:base64.b64encode((r/n).read_bytes()).decode() for n in names if (r/n).is_file()}
script=r"""
import base64,datetime,json,os,shutil,subprocess,sys
from pathlib import Path
os.umask(0o077);payload=json.load(sys.stdin);r=Path.home()/'.local/share/rover-ops'
backup=r/'backups'/datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup.mkdir(parents=True)
for n,data in payload.items():
 if (r/n).exists():shutil.copy2(r/n,backup/n)
 (r/n).write_bytes(base64.b64decode(data))
subprocess.run([str(r/'.venv/bin/python'),'-m','py_compile',str(r/'server.py'),str(r/'audio_service.py')],check=True)
subprocess.run(['node','--check',str(r/'app.js')],check=True)
launcher=Path.home()/'.local/bin/rover-ops';launcher.parent.mkdir(parents=True,exist_ok=True)
launcher.write_text('#!/bin/sh\nexec "$HOME/.local/share/rover-ops/.venv/bin/python" "$HOME/.local/share/rover-ops/cli.py" "$@"\n');launcher.chmod(0o700)
unit=Path.home()/'.config/systemd/user';unit.mkdir(parents=True,exist_ok=True)
shutil.copy2(r/'rover-ops.service',unit/'rover-ops.service')
entry='''[Desktop Entry]
Type=Application
Name=Rover Ops
Comment=DebHype robot operations, telemetry and GGWave messaging
Exec=/usr/bin/chromium --app=http://127.0.0.1:9475/
Icon=applications-engineering
Terminal=false
Categories=Utility;
'''
for folder,name in [(Path.home()/'.local/share/applications','rover-ops.desktop'),(Path.home()/'Desktop','Rover Ops.desktop'),(Path.home()/'.config/autostart','rover-ops.desktop')]:
 folder.mkdir(parents=True,exist_ok=True);file=folder/name
 if file.exists():shutil.copy2(file,backup/(name+'-'+folder.name))
 file.write_text(entry);file.chmod(0o700)
subprocess.run(['systemctl','--user','daemon-reload'],check=True)
subprocess.run(['systemctl','--user','enable','--now','rover-ops'],check=True)
print(json.dumps({'installed':str(r),'backup':str(backup),'console':'http://127.0.0.1:9475/','autostart':'desktop login','launcher':str(Path.home()/'Desktop/Rover Ops.desktop')}))
"""
parser=argparse.ArgumentParser(description='Deploy Rover Ops to an already provisioned Linux station.')
parser.add_argument('--station',default=os.environ.get('ROVER_OPS_STATION'),help='SSH target such as winhype@station.local (required)')
args=parser.parse_args()
if not args.station:
    parser.error('provide --station or set ROVER_OPS_STATION; no station is assumed')
subprocess.run(['ssh','-o','BatchMode=yes',args.station,'python3 -c '+shlex.quote(script)],input=json.dumps(files),text=True,check=True)
