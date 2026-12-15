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

## References

- Armbian's [Board Support Rules](https://docs.armbian.com/User-Guide_Board-Support-Rules/)
  define Standard Support and state that it applies per SBC.
- Armbian's [board configuration reference](https://docs.armbian.com/build-framework/board-configuration/)
  describes `.conf` boards as Standard Support and distinguishes other tiers.
