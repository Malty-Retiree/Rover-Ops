# Rover Ops Store-client demonstration

The Store target includes an offline demonstration for App Review and local
testing. It does not require a Linux Companion, rover, account, network, or
credentials.

1. Launch Rover Ops.
2. Select **Use offline demonstration**.
3. Verify the displayed station is `Offline demo station`, the state is
   `demo_ready`, and the safety message says no Companion or rover connection
   is attempted.

The demonstration intentionally exposes only readiness information. Pairing
requires a separately enabled Linux Companion and is not needed to evaluate
the app's basic interface.

## Store scope statement

Rover Ops is a robotics utility. The Store client contains no public feed,
user discovery, comments, sharing feature, social-media capability, or
user-generated-content distribution. It does not embed SSH, a terminal,
RTAB-Map, ROS, or rover control binaries.
