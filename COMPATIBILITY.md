# Compatibility and current scope

## Device support matrix

| Profile | Status | Rover Ops behavior |
| --- | --- | --- |
| `waveshare.ugv-rover.pi-ros2` | Supported after acceptance | Read-only identification, reviewed mapping deployment, guarded operation. |
| `waveshare.ugv-rover.pi-ai` | Detect-only | Identification and evidence only; no deployment or Rover Ops drive authority. |
| Waveshare Jetson, M2, Beast, WAVE ROVER, or unknown variants | Unreviewed | Do not select a substitute profile or deploy. Record inventory and mark `needs_review`. |

See the [hardware acceptance checklist](docs/HARDWARE-ACCEPTANCE-CHECKLIST.md)
before first supervised commissioning of the supported profile.

## Validated project configuration

- Waveshare UGV Rover Pi ROS 2 platform using the vendor ROS 2 Humble environment.
- A rover-side `ws` account with an operator-approved SSH key and a pinned host key.
- RTAB-Map, OAK camera, LiDAR, odometry, and the supplied guarded ROS mapping resources.
- Debian 12 Linux operations station on x86_64 or ARM64 with a browser, Python 3.9+, systemd user service support, and a Bluetooth or USB controller.
- ARM64 Armbian stations running on a board that Armbian currently lists as **Standard Support** are supported for the portable Companion core. The preflight report records the detected distribution and architecture.
- DualSense-class wireless controller mapping: Options = Ready, Cross/X = Stop, left stick = travel, right stick = yaw. The previously tested Saitek profile remains diagnostic-only.
- macOS 14+ Apple Silicon for the native Rover Ops app and local map-review workflow.

## Deliberate limitations

- The first factory AP-to-network transition remains a vendor setup task. Rover Ops remembers the resulting address and turns it into a repeatable station workflow.
- A fresh installation needs rover-side SSH authorization and a reviewed mapping deployment; this repository does not bypass the rover's access control.
- Manual mapping is the current priority. Autonomous Explore is excluded from that path.
- Camera lights are requested values; physical brightness is not measured. Pan/tilt stays locked while ROS mapping is active to protect camera alignment.
- Live compatibility must be verified on each new rover before a floor drive. The readiness check is read-only and is not a motion commissioning test.
- ARM64 support covers the Python service, browser Companion, profiles, and read-only preflight. Board-specific Bluetooth, controller, audio, Wi-Fi, camera, GPIO, and power behavior remain acceptance items; no SBC peripheral is implied to work merely because the core installs.
- Armbian calls support per board, not per board family. Use its current board status and do not treat Community maintained, WIP, or end-of-service images as the supported station baseline.

## Recommended operating network

Use a stable address: a DHCP reservation, a local DNS name, or a Tailscale address. Enter that address in Rover Ops once. The station remains local-only by default; it does not expose the dashboard through a public URL.
