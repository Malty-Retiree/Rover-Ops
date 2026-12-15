# First run: from unopened rover to useful work

Rover Ops starts where many Waveshare rover owners start: the rover is new, it is on its own access point, and the operator needs to move quickly from first connection to a controlled mapping run.

## 1. Commission the rover network

1. Power the rover in a clear, supported area. Do not begin a mapping or drive session.
2. Join the rover's factory Wi-Fi access point from a phone or laptop.
3. Use the Waveshare setup page to join the rover to the network you intend to use. Follow vendor documentation for the exact access-point name and page address for your model.
4. Record the rover's new network address. A fixed DHCP reservation or Tailscale address is strongly recommended so it does not change between runs.

Rover Ops deliberately does not try to silently reconfigure the rover's Wi-Fi. The manufacturer setup page remains the authority for that first network handoff.

## 2. Install the station

On Debian, run the guided installer from the repository:

```sh
sh DebHype-Ops/install.sh
```

It installs the core dashboard and guarded manual-control path first, then
offers the optional GGWave communications add-on and developer inspection
tools. If GGWave is unavailable, the installer continues with communications
marked unavailable; manual driving and mapping remain available.

## 3. Identify the rover and make the station remember it

On the Linux Rover Ops station, open **Tools & sensors → Connect a new rover**. Enter the address found above and the rover Linux account, then select **Save station connection**.

Saving changes only the local station configuration. It does not open a manual lease, start ROS, arm, map, or drive. The dashboard's normal status check then reports whether the rover is reachable. You can also run the station's read-only readiness check:

```sh
python3 DebHype-Ops/preflight.py --network
```

Before deploying any reviewed mapping resources, select the matching rover
profile using the local Companion API. The initial supported profile is
`waveshare.ugv-rover.pi-ros2`; `waveshare.ugv-rover.pi-ai` is inventory-only.
Profile selection and read-only inspection never arm, move, configure, or deploy
to a rover. The profile and onboarding endpoints are documented in
[`DebHype-Ops/openapi-v1.yaml`](DebHype-Ops/openapi-v1.yaml).

On a headless Linux station, the same local-only flow is available through the
launcher after installation:

```sh
rover-ops companion profiles
rover-ops companion select waveshare.ugv-rover.pi-ros2
rover-ops companion trust --confirm
rover-ops companion probe
rover-ops companion inspect
```

`trust` records that the operator checked an existing, pinned SSH host key; it
does not create one or accept an unknown fingerprint. `probe` makes a
read-only inventory request and compares its host architecture, Debian/ROS
baseline, and reviewed mapping files with the selected profile. `inspect`
records only a fresh read-only rover status connection after that evidence has
been reviewed.

For the graphical local flow, open `http://127.0.0.1:9475/companion.html` on
the Rover Ops station. The page is intentionally served only on the station;
it is not a mobile or public control page.

## 4. Verify before movement

With the rover physically ready and an operator at the stop point:

1. Confirm camera, rover link, controller, and guard status in Rover Ops.
2. Start or prepare a mapping session only while stationary. Confirm it reports **DISARMED**.
3. Center the controller and press **Options** for Ready.
4. Select **Connect controller**. This claims a disarmed control lease only.
5. Confirm the floor is clear, then select **Arm drive**.
6. Drive with left-stick travel and right-stick yaw. Cross/X is Stop and disarm.
7. Select **Stop & save map** before power-down.

If anything looks wrong, use **STOP ROVER** and inspect the reported reason. Do not retry an uncertain command automatically.

## What Rover Ops does not promise

- It does not discover every rover model automatically or replace the vendor's initial Wi-Fi setup.
- It does not make a factory rover safe to operate without normal site checks, supervision, and an accessible physical stop.
- It does not start autonomous exploration for a manual mapping run.

Those boundaries are intentional: the goal is low friction once the rover has joined your network, without obscuring who has drive authority.
