# DebHype Rover Ops — Human Handoff

## Current live state (end of session)

- Rover is in ROS mapping mode, **RTAB-Map is running**, and the sensor guard reports `DISARMED`.
- No Explorer/autonomous operation was requested.
- Manual limit for the current session is `0.10 m/s`.
- The previous map was saved and verified before restart. Latest verified copy: `/home/ws/ugv_ws/rtabmap-ops_20261204_131119_6cc592f39ef34b9192560bf33415bdca_saved_20261204_213329_8824c1fab3064ad48717235d2e47b7f0.db` (plus `.pgm`/`.yaml`).
- DebHype service runs at `http://127.0.0.1:9475/`. It is local-only.

## Operator workflow

1. Open Rover Ops on DebHype and refresh the browser.
2. Verify camera/map and Rover guard status. Mapping must say `DISARMED` before connecting manual control.
3. Center sticks and press **Options** on the paired Wireless Controller.
4. Click **Connect controller**. This claims a disarmed lease only.
5. Confirm floor clear, then click **Arm drive**.
6. Drive with **left stick Y** (forward/reverse) and **right stick X** (yaw / turn in place). Center sticks commands zero.
7. Press **Cross/X** to stop and disarm. Link loss, sensor failure, and mode change also stop/disarm.

R2 is intentionally unused for mapping drive. Continuous proportional stick drive is the selected operating model.

## Dashboard controls

- **Mapping speed** is a next-session setting, 0.10–1.30 m/s in 0.05 steps. Its selected value is sent with `Start new map`; it does not alter an active map.
- **Chassis light intensity** and **Head / camera light intensity** are 0–255 sliders. Use **Apply lights** for an explicit one-shot request.
- **Start camera** requests ROS camera start and does not arm the chassis.
- During ROS mapping, pan/tilt is deliberately locked so camera alignment cannot corrupt mapping. In Standard (non-mapping) mode the existing hat/camera controls remain applicable.

## Important deployment notes

Local source: `/Users/andrewr.tucker/Documents/ChatGPT/ROS`.

Deploy DebHype after changes:

```sh
cd /Users/andrewr.tucker/Documents/ChatGPT/ROS/DebHype-Ops
python3 build_control.py
python3 -m unittest discover -s . -p 'test_*.py'
python3 deploy.py
ssh winhype@100.126.170.84 'systemctl --user restart rover-ops'
```

`deploy.py` creates timestamped backups at `~/.local/share/rover-ops/backups/` on DebHype. The service must be restarted after deployment; a successful file install alone does not reload its Python process.

## Startup issue and current workaround

The bundled `new-map` path sometimes races the Docker container lifecycle: it stops the old interactive container and immediately injects the ROS launch. A readiness wait was added in `RoverOps/rover_control.py`, but the automated path still exited with Docker code 137 in this session.

The proven safe workaround, used tonight, is:

1. Start `ugv_rpi_ros_humble`.
2. Confirm it remains running for at least three seconds.
3. Start only `rover_mapping.launch.py` inside it.
4. Verify `rtabmap` and `rover_sensor_guard.py` are present, then read `/sensor_guard/status` and require `DISARMED`.

Do **not** start Explorer as part of the workaround. It is not needed for joystick mapping.

Root scripts to inspect:

- `RoverOps/rover_control.py` — lifecycle and mapping launch
- `RoverOps/new_map_ops.py` — map rollover/verification
- `rover_sensor_guard.py` — motor interlock
- `rover_manual.py` — exclusive manual lease
- `DebHype-Ops/manual_link.py` — persistent DebHype-to-rover link
- `DebHype-Ops/joystick_service.py` — approved DualSense mapping

## Controller mapping

Approved device: `Wireless Controller` (DualSense-class, `/dev/input/js0` on DebHype).

- Options: controller Ready
- Cross/X: manual Stop/disarm
- Left stick Y: travel
- Right stick X: yaw
- R2: unused for mapping

## Remaining work for tomorrow

1. Finish the `new-map` lifecycle fix and add an automated regression test for a recently stopped container.
2. Verify the new dashboard control widgets in a browser against live ROS mapping; lights should be tested while stationary.
3. Surface active speed, guard mode, RTAB-Map health, and map filename directly in the dashboard.
4. Add rosbag recording controls: explicit Start/Stop, a named session folder, free-space guard, and post-stop index verification. Do not begin recording automatically on map start.
5. Resolve the local Mac ROS/OpenCV test environment separately; `rclpy` is absent and local OpenCV has a missing Homebrew `abseil` dynamic library. These do not indicate a rover failure.
6. Replace static/outdated wording in `index.html` with markup-native control cards (the current controls are safely inserted by `app.js` at load time).

## Do not regress these safety properties

- Never run autonomous Explore for manual mapping.
- Never run a second motor publisher or open a second serial owner.
- A new connection must be disarmed.
- Cross/X, stale controller data, link loss, sensor faults, and camera/mode change must stop/disarm.
- Preserve the macOS Rover Ops source; DebHype receives generated/copied deployment files.
