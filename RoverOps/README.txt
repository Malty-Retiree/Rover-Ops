ROVER OPS — MAC DEVELOPMENT BUILD

Installed: /Users/andrewr.tucker/Applications/Rover Ops.app
Full operating guide: ../DebHype-Ops/FIELD-OPERATIONS.md.

Open Connection & access and connect with the rover's SSH login.
The rover password is held in memory for this app session; no Keychain lookup is used.
Map and sensor status are read from the existing ROS bridge.

Rover identity & readiness is a separate read-only Companion-station view. It
uses the local station URL shown in the panel and displays its selected rover
profile and compatibility findings. It cannot deploy, arm, move, configure, or
authorize the rover.

Prepare mapping starts stationary. Confirm supply disconnected; lead clear,
wait for healthy sensors, then explicitly choose Explore to start movement.
In ROS mode, Stop is available without an unlock. Confirm DISARMED afterward.
Stop & save pauses mapping and verifies a database copy; export the database
or PGM/YAML ground map to your Mac. Saves may take several minutes.
Standard control mode saves before closing ROS and starting the factory app.

This is a locally signed Apple Silicon app for macOS 14+, not a store release.
Factory ROS/web interfaces retain their existing access permissions.
This app does not add a hardware emergency stop or bump detection.

Build: ./build.sh
Output: /tmp/RoverOpsBuild/Rover Ops.app
Build in /tmp to avoid cloud-folder metadata invalidating local signing.
Tests: python3 -m unittest discover -s RoverOps -p 'test_*.py' -v

VERSION 0.2 — OPERATIONS CONSOLE
Wide live camera above bounded Drive, Safety, Lights, and Pan/Tilt panels.
XYZ and heading show fresh odometry in the named reference frame, not a
calibrated absolute world pose. The map, mission actions and exports remain.
The ROS motor Stop also remains in the fixed sidebar while the page scrolls.
In Standard control mode, use the factory interface to stop chassis movement.

Camera: uses existing OAK RGB on the ROS bridge. Prefers an advertised
compressed image stream, otherwise reads RGB at 2 frames/s. Standard mode
uses the factory MJPEG stream. Old frames are dimmed and labelled delayed.
Reconnect video only reconnects the viewer. Start camera explicitly requests
the existing OAK start service, without arming motors or resuming exploration.

Lights: choose both brightness targets, then Apply lights; All off requests
zero on both channels. Requests go through the active controller, never a
second serial connection. A sent request is not measured physical brightness.

Pan/tilt: available only in Standard mode when the installed configuration
reports module_type 2. The app does not change this hardware configuration.
Targets are limited to pan -90..90 degrees and tilt -30..60 degrees.
Plus/minus adjusts the selected target by 5 degrees; Apply sends it.
Center requests zero on both axes. Camera movement requires a Mac unlock.
Pan/tilt Stop requires no unlock and remains usable during an accessory
request. Displayed angles are requested targets, not measured positions.
ROS-mode camera movement stays locked to preserve mapping alignment.
Center the camera and verify its alignment before preparing mapping again.

Native manual driving, software updates and AprilTag calibration are deferred.
Standard manual driving remains accessible through Open standard controls.
The app checks accessory availability over the existing authenticated SSH
connection, and disables controls if those checks become stale or fail.
No actions are replayed automatically on reconnect.

Validation on November 29, 2026: local build and offline checks only. The rover
was unreachable, so live frames, real lights and servo movement still need
on-rover verification. No robot-side files were changed for this update.

Swift regression checks (from the ROS workspace):
swiftc -DROVER_TEST -parse-as-library -module-cache-path /tmp/roverops-swift-cache -swift-version 5 -framework SwiftUI -framework AppKit -framework Security -framework LocalAuthentication -framework WebKit -lsqlite3 RoverOps/RoverOps.swift RoverOps/MissionStatus.swift RoverOps/CameraFeed.swift RoverOps/RoverConsole.swift RoverOps/LoginPipe.swift RoverOps/ReviewEngine.swift RoverOps/MapReviews.swift RoverOps/RoverCapabilities.swift RoverOps/CobraFlex.swift RoverOps/CobraConsole.swift RoverOps/TestMission.swift -o /tmp/roverops-mission-tests
/tmp/roverops-mission-tests

VERSION 0.3 — START NEW MAP
Start New Map is separate from Prepare mapping (which keeps a running session).
After disconnecting power and confirming lead clearance, choose Start New Map
in Mission & Map Files. Confirm Save & start new map and authorize the Mac.
The operation can take several minutes for a large previous database.

The app stops the current controller, saves a consistent SQLite copy of the
previous map, verifies it, closes an active mapper cleanly, and restarts the
mapping stack using a new unique database name. It does not delete old maps.
When no mapper is running, it preserves the most recently modified working
rtabmap*.db database instead. Ground PGM/YAML capture is available only when
the old mapper is running and publishes a valid occupancy grid.

A fresh session is reported ready only after its database path and DISARMED
state are confirmed. Explore remains a separate operator action. During the
transition, previous map imagery and pose are hidden; the ROS connection is
renewed afterward so the old map is not presented as the new session.
Export to this Mac remains available for the verified previous database.

Saving, verification, state checks or clean shutdown failures block the fresh
launch. If launch or readiness confirmation fails after saving, the error
reports the recovery copy; check rover status before retrying. The saved copy
is retained. There is no automatic retry, rearming or exploration request.

The app makes a per-session copy of the commissioned mapping launcher and
changes only its database assignment. The original commissioned launch file
and previous databases stay intact. If that assignment no longer matches the
reviewed launcher, the app refuses to rotate the session until it is reviewed.

Validation: 30 offline Python regression tests; Swift checks for session display
reset and transition handling, plus existing mission/camera/pose/accessory
checks; signed build and rendered UI checked. Start New Map has not been run
on the rover by the assistant. The operator will perform the first live run.

VERSION 0.3.1 — LOGIN REPAIR
Removed the external security/Keychain lookup that caused repeated login-keychain
prompts. The old Keychain item is untouched. Enter the rover SSH password in
Connection & access once per app session, then select Connect. Refresh and
mission requests reuse it for that host/account; a changed account does not
receive the cached password. Clear session login or quit to forget it.
Password transfer to SSH uses a private local socket with owner-only directory
permissions and same-user peer checks. Passwords are not written to files,
process arguments, environment variables, or application logs.
SSH host-key checking and Mac/Touch ID authorization for operations remain.
Choose Deny on any old security prompt, quit the previous app completely, and
reopen the updated app. This repair does not change the Mac or keychain password.
Validation: dummy-password helper transfer, permissions, cleanup and invalid
input checks passed without Keychain or rover access. Dashboard regressions
passed during repair; signed installed 0.3.1 verified. Live SSH authentication
requires the operator to enter their rover password in the updated app.

VERSION 0.3.2 — SSH HANDOFF INPUT FIX
The 0.3.1 askpass helper inherited SSH stdin, which holds the remote Python
script. Netcat could consume that input, fail its password response, or leave
no script for the authenticated remote session. The original dummy test used
empty stdin and missed this interaction.
The helper now redirects its stdin from /dev/null, keeping the script input
exclusively for SSH. A new regression supplies unread dummy script data and
verifies helper exit status, exact dummy password output, and untouched script
input: previous helper failed 12/12 trials; fixed helper passed 12/12 trials.
No real credentials or rover access used in those tests. Session-only login,
host-key checking, Keychain isolation and operation authorization remain.
Quit Rover Ops completely and reopen before retrying Connect with the known
working rover SSH password. Version 0.3.2 is installed and signature verified.

0.4.0 — Operator-selected mapping speed
The MISSION & MAP FILES panel now includes NEXT MAP SPEED, a 0.10–1.30 m/s
forward ceiling with 0.25 and 0.50 m/s presets. The initial selection is 0.50 m/s
and is remembered on this Mac. Changing it does not affect a running mission.
Start New Map passes the selection to the rover. Prepare mapping and Explore
continue to use the existing session's speed. The sidebar and panel show the
active motor-guard limit only when the guard actually reports it; older sessions
show “Not reported by this session.”

After preserving the previous map, cleanly closing the mapper and stopping the
container, Start New Map installs the app's speed-aware launch/guard resources
and an atomic rover-ops-speed.json profile. Previous commissioned scripts are
backed up once as *.before-speed-settings. Unexpected source changes are refused.
The launcher sets both controller forward limits and the smoother limit from the
same validated profile. The guard uses it at the serial-command boundary and
publishes forward_limit_mps. Startup remains DISARMED. The app verifies all four
reported limits agree before declaring success; Explore rechecks before arming.
Reverse remains 0.10 m/s, turn limit 0.35 rad/s, acceleration/deceleration 0.30 m/s².
The published chassis rating is not a validated autonomous operating speed:
https://www.waveshare.com/product/raspberry-pi/ugv-rover.htm (1.3 m/s).
The next planned driving check is 0.50 m/s; no higher-speed drive was performed
as part of this update. Existing mapping parameters and map resolution remain.

Also clarified Stop confirmation: DISARMED telemetry now says
“Stop confirmed · motors disarmed”; there is no additional confirmation button.

VERSION 0.5 — SAVED MAPS & BUILT-IN 3D REVIEW
Stop & save map still disarms, pauses mapping, and verifies a saved database on
the rover. It now also queues an automatic download into a private library on
this Mac, verifies its length and SQLite integrity, and prepares a 3D review.
The review window shows download percentage, checking/preparation stages,
cancellation and retry. A processing failure never deletes the saved database.
Finished reviews remain available after the app quits or the rover disconnects.

Open Saved maps & 3D in the fixed sidebar (or Mission & Map Files).
The library includes the colored 3D scan with orbit/pan/zoom and a ground map
with optimized route and scale. Import saved map accepts an existing RTAB-Map
.db file, keeping the source unchanged. Review latest saved map can retrieve an
older rover save without pausing or modifying the current mission. Retrying a
verified local map needs no rover connection. Interrupted jobs can be retried;
partial downloads restart, completed verified downloads are reused.

Map data stays on this Mac. The built-in viewer needs no browser window,
localhost server, Python, NumPy, or internet connection. No review command arms
or moves the rover. The review uses a sampled display cloud (at most 500000
points); Show files reveals the complete PLY and PGM/YAML alongside map.db.
Review files live in ~/Library/Application Support/RoverOps/MapReviews/<UUID>/.
There is currently no delete function; remove/export management is deferred.

Preparing NEW reviews optionally uses an RTAB-Map desktop app separately installed
on this Mac; it is not included, installed, or downloaded by Rover Ops. Rover Ops automatically checks /Applications/RTABMap.app and the
user's Applications folder. Choose RTAB-Map… selects a compatible installation.
Its Contents/bin/rtabmap-export and Contents/Frameworks are used for that process
only. Tested with RTAB-Map 0.24.2. The processing runtime is not bundled into
Rover Ops yet; other Macs must install/select it. Already prepared reviews work
without the processor. Export uses g2o, RGB-D depth up to 4m, 3cm voxel sampling,
and retains the database's ground-cell resolution. No missing geometry is filled.
Preparation does not establish surveyed accuracy or complete site coverage.

Native review checks:
swiftc -module-cache-path /tmp/roverops-swift-cache -swift-version 5 -lsqlite3 RoverOps/ReviewEngine.swift RoverOps/TestReviewEngine.swift -o /tmp/roverops-review-engine-tests
/tmp/roverops-review-engine-tests
The TestReviewWorkflow harness additionally uses a real saved .db to verify
import, missing-processor failure with local DB retained, offline retry,
full export, ready-library reload and preservation of the original file.

VERSION 0.6 — COMMUNICATIONS & SENSORS
Open Communications & sensors in the sidebar, or Messages & details in the
compact console summary. The native panel includes a GGWave message composer,
Normal/Fast/Fastest mode selection, a 120-byte UTF-8 limit, listener status,
persistent sent/received/failed counts, queue depth and recent message history.
Queued and transmitting states progress to Sent (local acoustic confirmation)
or Failed. Sent does not imply a remote acknowledgement. No send is retried
by the app automatically after a connection failure; check history before retry.

The panel also shows fresh carrier temperature, humidity, station pressure,
Meshtastic connection/channel use and internal GNSS reports with sample age.
Missing/stale telemetry stays unavailable. Position is context, not navigation.
The compact console summary avoids adding another large scrolling dashboard.

Uses the existing authenticated SSH session and the rover's owner-only GGWave
control socket. No new web write endpoint, Grafana plugin, robot service or
motor-control operation is introduced. Receiving a GGWave message does not
execute robot commands. Changing the rover/account invalidates the old snapshot.
Controls require a current connection and fresh listener check; clearing the
session login disables sending. Sensor readings expire in the UI as they age.

Validation: 43 Python regressions, native capability freshness/account/UTF-8
checks and existing native mission/camera/accessory checks passed. Bundled
capability status was tested against the live rover. The installed app's native
Send button transmitted "Rover Ops audio ready"; the UI confirmed local audio
playback, cleared the draft and added the sent message to history. Environmental
readings and the existing phone message history appeared live. No mission,
mode, lights, servos or motor actions were requested during validation.
Installed app version/signature: 0.6.0, locally signed.

VERSION 0.6.1 — EXPLORE STARTUP SERVICE REPLIES
Explore was failing before arm with controller get_parameters and guard disarm
reply timeouts while sensor telemetry remained healthy. New request nodes have
unique names and allow a one-second reply-discovery interval. Read-only parameter
and lifecycle queries, plus idempotent disarm, may retry within the existing
15-second response budget. Arm and other actions are never retried. Pending
requests and clients are cleaned up, and the overall Explore check budget is
120 seconds so multiple readiness checks can finish without the outer process
being killed prematurely. Motor guard, interlocks and speed settings unchanged.
47 offline regression checks passed, including lost replies, bounded failure,
explicit rejection and no arm retry. Three live speed-check rounds and lifecycle
checks ran without requesting arm or navigation. Updated helper installed into
the open app and signed; the next action reads it without requiring a restart.


VERSION 0.7.0 — EXPLAINED MISSION STATUS & OPERATOR GUIDE
ROVER STATUS appears above the camera with the observed action, reason and next
operator step. It uses fresh guard output/ownership and command-stream health;
a nonzero command is labelled as a command, never measured wheel motion.
Stop requests remain unconfirmed until a fresh disarmed/fault report arrives.
Service errors retain original evidence and do not claim an uncertain operation
never executed. Faults, missing telemetry and charging take display priority.

The app observes /rosout to explain frontier exhaustion, route/progress failures,
mapping data/synchronization, navigation timing and unclassified component
warnings/errors. Current notices expire after 30 seconds; bounded history and
repeat counts remain for this connection. Repeated generic exploration pauses
do not overwrite the specific no-target report. The latest observed target
outcome is labelled as one target, and retained old results are not new stops.

Save diagnostic report exports state, freshness, source evidence and app history
as local text. Operator guide opens the bundled Operator-Guide.txt in the app.
It includes workflows, architecture, interlocks, diagnosis, read-only commands,
observed container/package versions and rover configuration SHA-256 fingerprints.
No robot service, motor configuration or map file is changed by this release.

Mission status regression harness (no rover connection or movement):
swiftc -DROVER_TEST -parse-as-library -module-cache-path /tmp/roverops-swift-cache -swift-version 5 -framework SwiftUI -framework AppKit -framework Security -framework LocalAuthentication -framework WebKit -lsqlite3 RoverOps/RoverOps.swift RoverOps/MissionStatus.swift RoverOps/CameraFeed.swift RoverOps/RoverConsole.swift RoverOps/LoginPipe.swift RoverOps/ReviewEngine.swift RoverOps/MapReviews.swift RoverOps/RoverCapabilities.swift RoverOps/CobraFlex.swift RoverOps/CobraConsole.swift RoverOps/TestMissionStatus.swift -o /tmp/roverops-status-tests
/tmp/roverops-status-tests

Component history starts at connection time and is reset on reconnect. Export
before reconnecting. No historical log scraping or archival fleet logger is
introduced. Exact unknown causes remain unknown; fresh data does not certify
lighting quality, map accuracy, room coverage or physical stopping.

0.7.1 — COMPLETED MAP DOWNLOAD VERIFICATION (DECEMBER 1, 2026)
The progress meter could populate URL's cached fileSize resource value while a
transfer was growing. Final verification reused that stale size and rejected a
complete database. All map-size checks now use fresh filesystem attributes;
incomplete-file errors include received and expected byte counts.
Retry verifies a complete download.partial and promotes it to map.db before
attempting SSH. Interrupted verification can therefore recover fully offline.
SQLite integrity/schema validation and exact expected-byte matching remain.
Validation: growing-file size regression, real offline completed-partial recovery
with unavailable SSH and processor, existing review-engine tests, 47 Python tests,
and signed macOS build. Real recovered-map processing is checked separately.

0.7.2 — OFFLINE CONNECTION TERMINATION (DECEMBER 1, 2026)
macOS termination logs showed launchd exit (2,13,13): SIGPIPE. SSH input was
written with FileHandle.write without suppressing that signal. An offline SSH
child can timeout/exit while a bundled script larger than the pipe buffer is
still being written, terminating Rover Ops during unrelated map interaction.
SSH.writeScript now applies Darwin F_SETNOSIGPIPE to that input descriptor,
turning an early reader exit into a handled error. Input is closed and SSH is
reaped even after a failed write. Existing nonzero SSH diagnostics take priority.
TestSSHBrokenPipe keeps default SIGPIPE disposition and covers a closed reader
and a child that consumes only part of a large script before exiting.

0.8.0 — COBRAFLEX FLEET MEMBER
Fleet selection now separates the commissioned ROS Rover from the stock ESP32
CobraFlex at 192.168.1.173, MAC D8:3B:DA:4D:66:54. Primary compute is Unassigned.
CobraFlex has native battery, wheel rpm, odometry counters, Wi-Fi strength,
freshness, identity validation, editable local address, bounded session history,
and explicit Stop with near-zero feedback verification. Its panel exposes no
drive commands or unsupported ROS capabilities. Wi-Fi responses are reduced to
identity/signal values; returned credentials are never logged or persisted.
Transport rejects redirects and non-private IPv4 targets, uses no HTTP cache,
and bounds request durations. Polling only reads identity and chassis feedback.
Stop is a network command, not a hardware emergency stop or disarm.

Cobra regression checks (no hardware or movement):
swiftc -parse-as-library -module-cache-path /tmp/roverops-swift-cache -swift-version 5 RoverOps/CobraFlex.swift RoverOps/TestCobraFlex.swift -o /tmp/roverops-cobra-tests
/tmp/roverops-cobra-tests
Optional live read-only identity/telemetry check:
/tmp/roverops-cobra-tests --live-read-only

VERSION 0.9.0 — TEST MAPPING & PERSISTENT STOP DIAGNOSTICS
Test mapping starts a uniquely named rtabmap-test_ database without making a
previous-map snapshot or offline backup. Existing database files stay in place.
The current controller is stopped and an active mapper must close cleanly before
the stack restarts. Database identity, DISARMED state and speed verification
remain required; Explore is a separate request. Save-first Start New Map remains.

Test mapping and Explore each use one button click after lead clearance. These
actions and the explicit lead-clear confirmation no longer request a Mac
biometric unlock. Readiness checks and the motor guard are unchanged.

While connected, the app automatically snapshots guard faults/disarm transitions,
explorer exhaustion/pauses, failed or canceled targets, route/progress failures,
lost connections/guard telemetry and 30 seconds of observed forward inactivity.
Commanded turns are excluded from the inactivity check. These are observations,
not automatic diagnoses or recovery requests. Target identities/counts and route
publication counts are separate; path updates do not prove a changed destination.

Up to 50 incident snapshots across rovers persist on this Mac at
~/Library/Application Support/Rover Ops/mission-incidents.json. The panel and
export filter by rover host. Reconnect resets live evidence without replaying
archived incidents as current state. Reports exclude nested archives; each
snapshot is capped at 24,000 characters. An unreadable archive is left intact
and an error is displayed. Diagnostics are captured only while this app runs
and receives telemetry, not while disconnected or closed. No robot-side logger
or autonomous retry was installed.

VERSION 0.9.1 — INHERITED SERIAL CALLBACK TIMEOUT FIX
Contain serial exceptions in vendor pan/tilt and LED callbacks at the guarded
driver, preserve the latched fault and inhibit accessory replay until explicit
operator recovery. Motor-send failures share the same fault path. Duplicate
serial errors are logged only on fault/reason change to avoid repeated floods.
The fix was tested with the actual ROS/vendor driver in a no-network, no-device,
read-only disposable container using fake serial, including persistent failures
of the zero command. Production mapping remains stopped after installation.

Local regressions: python3 -m unittest test_rover_serial_fault test_rover_sensor_guard test_rover_manual -q
ROS regression: test_rover_serial_ros.py, restricted to fake serial and namespace
/rover_guard_test_serial; do not run against physical devices.

VERSION 0.9.3 — EXPLICIT, BOUNDED PREVIEW DEMAND
Video is off by default. Explicit Show/Hide preview controls apply to ROS and
factory viewing; leaving/hiding the panel releases demand and reconnect does
not restore it. The ROS viewer subscribes only to the dedicated 640 x 360 /
1 fps / 32 KiB JPEG topic and never falls back to a full-size source.
rover_preview.py is a separate lazy ROS reader/encoder attached to the mapping
launcher; all original mapper and camera inputs/parameters remain intact.

VERSION 0.10.0 — MAP-FIRST VIEW & NAV2 PROGRESS
One-window Rover console with a large map, compact fault summary and goal
feedback. Video, accessories, diagnostics and map-file management are secondary.
Goal states distinguish accepted/executing/canceling and terminal results;
matching Nav2 feedback is read at 1 Hz with five-second freshness limits.
Goal IDs, ordering, stale packets and terminal replay are validated. No
navigation behavior, parameter, motor or map-processing changes.
