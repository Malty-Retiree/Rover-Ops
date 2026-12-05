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

## 3. Make the station remember the rover

On the Linux Rover Ops station, open **Tools & sensors → Connect a new rover**. Enter the address found above and the rover Linux account, then select **Save station connection**.

Saving changes only the local station configuration. It does not open a manual lease, start ROS, arm, map, or drive. The dashboard's normal status check then reports whether the rover is reachable. You can also run the station's read-only readiness check:

```sh
python3 DebHype-Ops/preflight.py --network
```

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
