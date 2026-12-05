# Contributing to Rover Ops

Rover Ops is an operator product with safety-critical control boundaries. Small, reviewable changes are preferred.

1. Work from `main` and describe the operator outcome in each commit.
2. Keep macOS and Linux workflows aligned, or document a deliberate parity gap.
3. Do not add a second motor publisher, direct serial writer, automatic re-arm, automatic reconnect, or automatic Explore behavior.
4. Keep credentials, private keys, map databases, recordings, local IP history, and workstation `config.json` out of Git.
5. Run the affected tests before publishing:

   ```sh
   python3 -m unittest discover -s . -p 'test_*.py'
   python3 -m unittest discover -s RoverOps -p 'test_*.py'
   node --check DebHype-Ops/app.js
   ```

6. Test motion only with an operator physically ready, an accessible stop, and an explicit test plan. A passing offline test never authorizes a drive test.

For dashboard changes, favor a clear sequence over adding more controls. The operator should be able to tell: **what is connected, whether drive is disarmed, what they can do next, and how to stop.**

## Documentation naming

Use stable, human-facing names for current guides (`FIELD-OPERATIONS.md`,
`GETTING_STARTED.md`, and `docs/CONTROLLER-MAPPING-CHECKLIST.txt`). Put dated
session notes, audits, and experiments under `docs/archive/`. Avoid labels such
as “handoff,” “tonight,” or “daytime plan” in current operator documentation.
