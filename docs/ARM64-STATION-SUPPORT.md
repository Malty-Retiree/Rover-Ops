# ARM64 Linux station support

Rover Ops supports its portable Linux Companion core on Debian 12 ARM64 and on
ARM64 Armbian installations for boards that Armbian currently classifies as
**Standard Support**. This scope is deliberately narrower than "every ARM
board": Armbian assigns status per board, and support can change over time.

## What is covered

- The local-only Companion web service and browser UI.
- Profiles, onboarding evidence, and read-only rover identification.
- The preflight report and its architecture/distribution classification.
- The automated portable-core test suite, including an ARM64 GitHub Actions
  runner.

## Before a field session

1. Install a current 64-bit Armbian image for a board shown by Armbian as
   Standard Support. Do not substitute Community maintained, WIP, or end of
   service images for this baseline.
2. Install Rover Ops using `DebHype-Ops/install.sh`, then run
   `~/.local/share/rover-ops/.venv/bin/python ~/.local/share/rover-ops/preflight.py --json`.
3. Record the platform result, board model, image version, and kernel in the
   hardware acceptance record.
4. Validate the actual Bluetooth/USB controller, network adapter, audio, and
   any attached camera or GPIO separately. Those integrations depend on the
   board and its kernel; the core classification never grants motion approval.

The preflight tool only reads local information (and, when asked, performs one
read-only SSH identity check). It does not start mapping, arm a guard, or send
a wheel command.

## Field-verified reference platform

The first recorded ARM64 station reference is a **FriendlyElec NanoPC-T4**
(RK3399). On 2026-12-15, Rover Ops verified the following platform facts by a
read-only SSH inventory command:

| Item | Recorded value |
| --- | --- |
| Architecture | `aarch64` |
| Image | Armbian `26.11.0-trunk.164` (Debian Trixie user space) |
| Kernel | `6.18.67-current-rockchip64` |

This confirms the portable-core target works on real NanoPC-T4 hardware. The
host name, account, and network address are intentionally not published. The
recorded image is a trunk build, so it is evidence for compatibility rather
than a recommendation to deploy trunk images broadly; release selection and
board support status must still be checked for each deployment.

## References

- Armbian's [Board Support Rules](https://docs.armbian.com/User-Guide_Board-Support-Rules/)
  define Standard Support and state that it applies per SBC.
- Armbian's [board configuration reference](https://docs.armbian.com/build-framework/board-configuration/)
  describes `.conf` boards as Standard Support and distinguishes other tiers.
