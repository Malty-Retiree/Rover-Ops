# Rover Ops

**An operator-first mapping and teleoperation station for the Waveshare UGV Rover platform.**

Rover Ops brings the factory web page, ROS launch terminals, camera views, and map files into a deliberate working flow: connect the rover, see its health, prepare a map, drive manually, and save the result. The goal is useful field work, not keeping an operator in developer tools.

> Rover Ops is an independent project and is not a Waveshare product or an endorsement by Waveshare. It works alongside vendor software; it does not replace physical emergency-stop practices, hardware documentation, or commissioning procedures.

## What an operator gets

- A single local dashboard for camera, controller state, guarded manual drive, mapping, lights, and telemetry.
- Manual controller driving while RTAB-Map records the run. Autonomous Explore is not part of this manual-mapping workflow.
- An explicit, bounded control lease: new connections begin disarmed; controller stop, stale input, link loss, sensor faults, and mode changes remove drive authority.
- A map-first workflow: start stationary, drive manually, then stop and save a verified map database.
- A portable station setting for the rover address. After the vendor AP setup joins the rover to a network, enter its new address once under **Tools & sensors → Connect a new rover**.
- macOS Rover Ops for native map review and Linux/DebHype Rover Ops for an always-ready operations station.

## Start here

1. Read the [first-run guide](GETTING_STARTED.md). It covers the normal Waveshare AP-to-network step without assuming you are a developer.
2. Check the [supported setup and limits](COMPATIBILITY.md).
3. On a Debian station, run [`DebHype-Ops/install.sh`](DebHype-Ops/install.sh), choose the optional communications/developer tools when prompted, enter the rover address in its local `config.json`, then run the read-only readiness check before a field session.
4. Use the [field operations guide](DebHype-Ops/FIELD-OPERATIONS.md) for the current mapping sequence.
5. Keep the [controller mapping checklist](docs/CONTROLLER-MAPPING-CHECKLIST.txt) beside the station during a first commissioning run.

For a concise partner-facing description, see [Waveshare partner overview](WAVESHARE-OVERVIEW.md).

## Project layout

| Area | Purpose |
| --- | --- |
| `RoverOps/` | Native macOS mission-control app and local saved-map review. |
| `DebHype-Ops/` | Local Linux station dashboard, controller bridge, configuration, and service. |
| `docs/` | Human-facing controller checklist and archived engineering records. |
| Root `rover_*.py` | Shared mapping, sensor guard, manual-lease, camera-preview, and speed-control resources deployed to the rover. |

## Safety model

The sensor guard is the only writer at the motor serial boundary. Manual driving obtains a short-lived lease through that guard rather than starting a second motor publisher. A mapping session begins disarmed. No setting, camera action, dashboard load, reconnect, or network change can arm the rover automatically.

This repository contains no passwords, private keys, maps, recordings, or workstation configuration. See [CONTRIBUTING.md](CONTRIBUTING.md) before changing control behavior and [SECURITY.md](SECURITY.md) before reporting a concern.

## Current release

The current aligned product baseline is **0.10.1**. macOS and DebHype are
maintained as one Rover Ops product; platform-specific transport is allowed,
but an operator capability must be aligned or documented as a parity gap.
