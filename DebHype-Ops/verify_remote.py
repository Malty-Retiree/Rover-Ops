import urllib.request,urllib.error,json,re,fcntl,array
base='http://127.0.0.1:9475'
html=urllib.request.urlopen(base).read().decode();token=re.search(r'name="csrf-token" content="([^"]+)"',html).group(1)
checks=[]
def check(name,headers,body,wanted):
    request=urllib.request.Request(base+'/api/send',data=json.dumps(body).encode(),headers={'Content-Type':'application/json',**headers})
    try:code=urllib.request.urlopen(request).status
    except urllib.error.HTTPError as error:code=error.code
    assert code==wanted,(name,code,wanted);checks.append(name)
check('Missing request token',{'Origin':base},{'text':'test','target':'station'},403)
check('Foreign origin',{'Origin':'https://example.org','X-CSRF-Token':token},{'text':'test','target':'station'},403)
headers={'Origin':base,'X-CSRF-Token':token}
check('UTF-8 length bound',headers,{'text':'é'*61,'mode':'fast','target':'station'},400)
check('Unknown audio mode',headers,{'text':'test','mode':'bad','target':'station'},400)
check('Unknown device',headers,{'text':'test','mode':'fast','target':'other'},400)
s=json.load(urllib.request.urlopen(base+'/api/state'));assert s['rover']['connected'] and s['station']['listening'];checks.append('Microphone and rover health')
with open('/dev/input/js0','rb',buffering=0) as f:
    axes=array.array('B',[0]);buttons=array.array('B',[0]);fcntl.ioctl(f,0x80016a11,axes,True);fcntl.ioctl(f,0x80016a12,buttons,True)
report={'checks_passed':checks,'joystick':{'axes':axes[0],'buttons':buttons[0]},'station_totals':s['station']['totals'],'stock':s['stock'],
        'station_messages':[{'text':m['text'],'direction':m['direction'],'status':m['status']} for m in s['station']['recent_messages'][:3]]}
print(json.dumps(report,indent=2))
