# Rover Ops — partner overview

Rover Ops is an independent operator layer for the Waveshare UGV Rover. It is
designed for the moment after a rover is opened, connected to a network, and
ready to do useful work: see the rover, connect a controller, map manually,
save the map, and review the result.

## What is useful today

- Local DebHype dashboard with camera, connection health, battery/environment
  telemetry, controller status, manual drive, map actions, and accessory
  controls.
- DualSense-class controller workflow: Options prepares the controller,
  left-stick travel and right-stick yaw drive the rover, and Cross/X stops and
  disarms it.
- Manual driving and RTAB-Map recording in the same session. Autonomous Explore
  is intentionally not part of this operator path.
- macOS Rover Ops for native map review and the Linux station for field use.
- A read-only first-run preflight and a single local installer for a fresh
  Debian workstation.
- A guided installer that treats GGWave communications as an optional add-on,
  so the core mapping experience is not blocked by legacy audio packaging.

## Integration boundary

Rover Ops uses the vendor ROS 2 environment and communicates through the rover's
existing SSH, camera, mapping, and guarded motor interfaces. The sensor guard
remains the only motor-boundary writer. The project does not replace Waveshare
firmware, the factory network setup page, physical emergency-stop practices,
or the vendor's hardware documentation.

## A good partner review

The most valuable review is on a representative production rover:

1. Factory AP setup and handoff to a stable local address.
2. Fresh Debian station install and read-only preflight.
3. Controller recognition and neutral-state behavior.
4. Stationary mapping start, manual drive, stop, and map save.
5. Camera and light behavior during and outside mapping.
6. Recovery from controller disconnect, network loss, and sensor fault.

No partner review requires autonomous exploration or an unattended rover.
