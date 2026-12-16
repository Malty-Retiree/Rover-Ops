# Rover Ops — App Review notes

Paste the following into the **Notes for Review** field for the macOS version.
Update it whenever the submitted binary's behavior changes.

> Rover Ops is a sandboxed robotics utility. It offers a complete offline
> demonstration and does not require hardware, an account, a network
> connection, credentials, or a Companion station for review.
>
> To evaluate the app: launch Rover Ops and select **Use offline
> demonstration**. The interface displays `Offline demo station` and
> `demo_ready`, and explicitly states that no Companion or rover connection is
> attempted.
>
> Optional pairing is limited to a Linux Companion that the operator has
> separately enabled and explicitly paired on their local network. The
> submitted macOS app uses the paired connection only for authenticated,
> read-only readiness information. It cannot drive, arm, deploy to, install
> software on, or otherwise control a rover. It does not include ROS,
> RTAB-Map, SSH, a terminal, or rover-control binaries.

## Reviewer test matrix

| Review path | Expected result |
| --- | --- |
| Launch, choose offline demonstration | Read-only demo state; no network request or hardware required |
| Decline local-network permission | Offline demonstration remains available |
| Do not enter pairing data | No station is contacted |
| Enter a malformed handoff | Clear local validation message; no network request |

Do not provide a live station address, pairing code, account, or rover access
unless a later version changes the review plan and a controlled test station is
explicitly prepared.
