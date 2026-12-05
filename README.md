# Rover Ops

Rover Ops is one operator product delivered on two stations:

- `RoverOps/` — the canonical macOS mission-control application.
- `DebHype-Ops/` — the Linux/DebHype delivery of the same mapping and manual-drive workflow.
- Root-level `rover_*.py` helpers — shared rover mapping, safety-guard, manual-lease, preview, and speed-control resources.

## Product rule

macOS and DebHype are not separate projects or experimental branches. They must remain aligned in operator workflow, safety state language, core controls, and documentation. Platform-specific transport or UI implementation may differ, but a capability must not exist on one station without being explicitly tracked for the other.

## Safety boundary

The rover sensor guard is the only motor-boundary serial writer. Manual control claims a bounded lease through that guard; it never starts a competing motor publisher. Mapping begins disarmed. Explicit operator arm is required, while Cross/X Stop, link loss, stale input, sensor fault, and mode change remove drive authority.

## Development workflow

1. Make shared control/safety changes at the root and cover them with tests.
2. Update both station deliveries or record an explicit parity gap.
3. Run the relevant local test suites before deploying.
4. Treat map databases, recordings, logs, credentials, and workstation configuration as run artifacts, not source.
5. Use the operator handoff in `DebHype-Ops/OPERATOR-HANDOFF-2026-12-04.md` when resuming field work.
