# Waveshare UGV Rover Pi ROS 2 — hardware acceptance checklist

Use this checklist only for the reviewed `waveshare.ugv-rover.pi-ros2` profile.
It is an evidence record, not a motion authorization. Complete it with a
responsible operator, an accessible physical stop, and the wheels suspended for
the first drive-link checks.

| Check | Evidence required | Pass |
| --- | --- | --- |
| Product identity | Kit, host (Pi 4/Pi 5), serial/asset identifier recorded | ☐ |
| Station platform | Station model, CPU architecture, image version, and preflight platform classification recorded | ☐ |
| Network handoff | Vendor AP setup completed; stable local address recorded | ☐ |
| SSH trust | Dedicated operator key works; fingerprint independently verified and pinned | ☐ |
| Profile | Companion profile selected: `waveshare.ugv-rover.pi-ros2` | ☐ |
| Read-only probe | Architecture, Debian Bookworm, ROS Humble, and reviewed files match | ☐ |
| Probe disposition | Result is compatible, not `needs_review` | ☐ |
| Power/safety | Battery/power arrangement inspected; physical stop reachable | ☐ |
| Sensor health | LiDAR, OAK camera, odometry, and mapping heartbeats are fresh | ☐ |
| Guard state | Sensor guard reports `DISARMED`; no fault or charging hold | ☐ |
| Camera alignment | Pan/tilt centered and mapping alignment visually confirmed | ☐ |
| Controller | Correct controller detected; sticks neutral; Stop control confirmed | ☐ |
| Wheels-up link check | Explicit manual lease can connect and Stop/disarm returns `DISARMED` | ☐ |
| Floor test approval | Operator documents site clearance and supervised test owner | ☐ |

## Stop conditions

Stop and mark the rover `needs_review` when the profile probe mismatches, a host
key changes, sensor data is stale, motor-guard status is unavailable, a serial
fault is reported, or a controller cannot remain neutral. Do not compensate by
changing profile data or bypassing the guard.

## Record

- Date/time:
- Operator:
- Rover/host identifier:
- Profile version:
- Probe result and notes:
- Controller model:
- Exceptions or follow-up work:
