#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
APP="/tmp/RoverOpsBuild/Rover Ops.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
swiftc -parse-as-library -module-cache-path /tmp/roverops-swift-cache -swift-version 5 -O -target arm64-apple-macosx14.0 -framework SwiftUI -framework AppKit -framework Security -framework LocalAuthentication -framework WebKit -lsqlite3 RoverOps.swift MissionStatus.swift CameraFeed.swift RoverConsole.swift LoginPipe.swift ReviewEngine.swift MapReviews.swift RoverCapabilities.swift CompanionState.swift CobraFlex.swift CobraConsole.swift -o "$APP/Contents/MacOS/RoverOps"
if [ ! -f /tmp/RoverOpsBuild/RoverOps.icns ]; then
 swiftc -module-cache-path /tmp/roverops-swift-cache Icon.swift -o /tmp/RoverOpsBuild/rover-icon
 /tmp/RoverOpsBuild/rover-icon /tmp/RoverOpsBuild/RoverOps.iconset
 if ! iconutil -c icns /tmp/RoverOpsBuild/RoverOps.iconset -o /tmp/RoverOpsBuild/RoverOps.icns; then
  # A missing icon must not invalidate an otherwise usable local development
  # build (some minimal CI macOS images reject generated iconsets).
  echo "Warning: icon conversion unavailable; building without a custom icon." >&2
  rm -f /tmp/RoverOpsBuild/RoverOps.icns
 fi
fi
if [ -f /tmp/RoverOpsBuild/RoverOps.icns ]; then cp /tmp/RoverOpsBuild/RoverOps.icns "$APP/Contents/Resources/"; fi
cp askpass "$APP/Contents/Resources/"
cp Operator-Guide.txt "$APP/Contents/Resources/"
cp MapReview.html "$APP/Contents/Resources/"
cp -R ../DebHype-Ops/profiles "$APP/Contents/Resources/"
python3 - "$APP/Contents/Resources/rover_control.py" <<'PYBUNDLE'
from pathlib import Path
import sys
source=Path('rover_control.py').read_text()
helper=Path('accessory_ops.py').read_text()
source=source.replace('from accessory_ops import perform as accessory_perform', helper+'\naccessory_perform=perform')
source=source.replace('from capability_ops import capability_perform', Path('capability_ops.py').read_text())
source=source.replace('from new_map_ops import start_new_map', Path('new_map_ops.py').read_text())
speed_module=Path('../rover_speed.py').read_text()
speed_helper=Path('speed_ops.py').read_text().replace('from rover_speed import validate_speed', speed_module)
resources={name:Path('../'+name).read_text() for name in ['rover_speed.py','rover_sensor_guard.py','rover_mapping.launch.py','rover_manual.py','rover_manual_relay.py','rover_manual_connect.py','rover_preview.py','rover_navigation_feedback.py']}
speed_helper=speed_helper.replace('BUNDLED_SPEED_FILES = {}', 'BUNDLED_SPEED_FILES = '+repr(resources))
source=source.replace('from speed_ops import configure_speed, verify_speed', speed_helper)
source=source.replace('        from rover_speed import validate_speed\n','').replace('            from rover_speed import load_profile\n','')
compile(source, 'rover_control.py', 'exec')
Path(sys.argv[1]).write_text(source)
PYBUNDLE
chmod 755 "$APP/Contents/Resources/askpass"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.andrewtucker.roverops</string>
<key>CFBundleIconFile</key><string>RoverOps</string>
<key>CFBundleName</key><string>Rover Ops</string>
<key>CFBundleExecutable</key><string>RoverOps</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.10.0</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSAppTransportSecurity</key><dict><key>NSAllowsArbitraryLoads</key><true/></dict>
<key>NSFaceIDUsageDescription</key><string>Authorize rover movement and operating mode changes.</string>
</dict></plist>
PLIST
xattr -cr "$APP"
codesign --force --deep --sign - "$APP"
