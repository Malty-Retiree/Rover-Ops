#!/usr/bin/env python3
"""Read-only release triage. This is not Apple validation or an approval predictor."""
import argparse
import datetime
import json
import plistlib
import re
import subprocess
from pathlib import Path


def audit(app, root):
    findings=[]
    def add(code, priority, title, evidence):
        findings.append(dict(code=code,priority=priority,title=title,evidence=evidence))
    info=plistlib.loads((app/'Contents/Info.plist').read_bytes())
    entitlements={}
    signed=subprocess.run(['codesign','-d','--entitlements','-',str(app)],capture_output=True)
    for value in (signed.stdout,signed.stderr):
        start=value.find(b'<?xml')
        if start>=0:
            try:entitlements=plistlib.loads(value[start:])
            except plistlib.InvalidFileException:pass
    if not entitlements.get('com.apple.security.app-sandbox'):
        add('MAS-001','blocker','Installed app is not sandboxed','No enabled App Sandbox entitlement in the installed signature')
    signature=subprocess.run(['codesign','-dvv',str(app)],capture_output=True,text=True)
    if 'Signature=adhoc' in signature.stderr:
        add('MAS-002','blocker','Development signing only','Installed signature is ad hoc, not a Store distribution archive')
    if not list(root.glob('*.xcodeproj')) and not list(root.glob('*.xcworkspace')):
        add('MAS-003','blocker','No Xcode submission project','Current build uses swiftc and a hand-written app bundle')
    for key,label in [('CFBundleVersion','Build number'),('LSApplicationCategoryType','Application category'),('NSLocalNetworkUsageDescription','Local network purpose string')]:
        if not info.get(key):add('META-'+key,'gap',label+' is missing','Installed Info.plist has no '+key)
    if info.get('NSAppTransportSecurity',{}).get('NSAllowsArbitraryLoads'):
        add('NET-001','review','Broad transport-security exception','Installed app enables NSAllowsArbitraryLoads')
    if not list((app/'Contents').rglob('PrivacyInfo.xcprivacy')):
        add('PRIV-001','gap','No packaged privacy manifest','Candidate files in Distribution are not part of the installed app')
    swift='\n'.join((root/name).read_text() for name in ['RoverOps.swift','CameraFeed.swift','RoverConsole.swift'])
    if '/usr/bin/ssh' in swift:
        add('ARCH-001','review','SSH subprocess architecture needs sandbox proof','RoverOps.swift launches system SSH and uses an askpass helper')
    locations=[]
    for name in ['RoverOps.swift','CameraFeed.swift','RoverConsole.swift']:
        for number,line in enumerate((root/name).read_text().splitlines(),1):
            if re.search(r'\b100\.(?:\d{1,3}\.){2}\d{1,3}\b',line):locations.append(name+':'+str(number))
    if locations:add('PRODUCT-001','gap','Personal network endpoints remain','; '.join(locations))
    if 'UserDefaults' in swift:
        add('PRIV-002','review','Review preference API privacy declaration','Candidate UserDefaults reason requires final code and SDK inventory review')
    if '/tmp/roverops-' in swift:
        add('PRIV-003','gap','Diagnostics use fixed temporary paths','Review container storage, consent and sensitive data handling before release')
    add('QA-001','manual','Live hardware and signed sandbox tests required','Static checks cannot verify stop behavior, map preservation, exports or robot compatibility')
    add('REVIEW-001','manual','App Review access and privacy materials required','Prepare reviewable operation without access to the owner’s private network')
    return dict(audit_date=datetime.date.today().isoformat(),app_version=info.get('CFBundleShortVersionString'),
                assessment='Engineering triage only; not ready for App Store submission',
                findings=findings)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    result=audit(args.app,Path(__file__).resolve().parents[1])
    args.report.write_text(json.dumps(result,indent=2)+'\n')
    counts={level:sum(f['priority']==level for f in result['findings']) for level in ['blocker','gap','review','manual']}
    print('Release triage: '+', '.join(str(count)+' '+level for level,count in counts.items()))
    print('Readiness is pending engineering work and Apple review; no app or robot settings changed.')

if __name__=='__main__':main()
