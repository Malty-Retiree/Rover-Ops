# Reproducing Rover Ops for a Waveshare UGV Rover

This guide reproduces the reviewed **Waveshare UGV Rover Pi ROS 2** workflow.
It does not claim that every Waveshare chassis or image is compatible. Unknown
or mismatched devices remain `needs_review` and must not receive a deployment.

## Before software

1. Assemble and power the rover as Waveshare directs, with its wheels safely
   suspended or the rover in a clear supervised area.
2. Complete Waveshare's first-use network setup. Rover Ops does not change the
   factory AP or Wi-Fi configuration.
3. Reserve a stable rover address and create a dedicated, least-privilege SSH
   account/key arrangement. Record and independently verify the rover host-key
   fingerprint before trusting it on an operator station.
4. Keep a physical stop and a responsible operator present for every later
   motion test. This guide contains no automatic movement step.

## Get and verify the source

```sh
git clone https://github.com/Malty-Retiree/Rover-Ops.git
cd Rover-Ops
make verify-linux
```

`make verify-linux` runs pure station, profile/onboarding, control, capability,
and distribution-policy checks. ROS, camera, and hardware-in-the-loop tests
need their documented native environments and are not silently substituted by
this command.

On macOS 14+ Apple Silicon, build the optional native operator app with:

```sh
make verify-macos
```

The generated app is at `/tmp/RoverOpsBuild/Rover Ops.app`. RTAB-Map remains a
separately installed optional processor; it is never bundled by this build.

## Install the Linux Companion station

On a Debian 12 workstation with Python 3.9+ and systemd user services:

```sh
sh DebHype-Ops/install.sh
```

The installer creates a local-only service. Enter the rover address and Linux
account in its local `config.json`, then run:

```sh
~/.local/share/rover-ops/.venv/bin/python ~/.local/share/rover-ops/preflight.py --network
```

The readiness check is read-only. It must pass before any field session, but it
does not commission motion.

## Identify and inspect the rover

On the Linux station, open `http://127.0.0.1:9475/companion.html`, or use:

```sh
rover-ops companion profiles
rover-ops companion select waveshare.ugv-rover.pi-ros2
rover-ops companion trust --confirm
rover-ops companion probe
rover-ops companion inspect
```

The probe inventories only architecture, Debian/ROS baseline, container state,
and reviewed resource files. A failed check persists `needs_review`; it never
falls back to a generic drive capability.

## macOS parity

The Mac app retains its direct SSH connection to the rover. Open **Rover
identity & readiness** and choose **Run direct probe** after connecting. It
uses the same read-only profile evidence format as Linux and does not require a
Linux Companion station or expose the station service over a network.

## Motion commissioning is separate

Only after the identity/readiness evidence is reviewed should an operator use
the existing field-operations checklist for a supervised, explicitly armed
test. No onboarding, probe, reconnect, camera view, or map review action can
arm a rover automatically.
