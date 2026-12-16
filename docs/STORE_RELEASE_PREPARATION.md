# macOS Store release preparation

This checklist keeps local engineering verification separate from the account
holder's signing and App Store Connect actions.  The Store target is a
sandboxed readiness client; Linux Companion software remains outside the
archive and RTAB-Map is neither bundled nor required.

## Local, repeatable checks

Run these from the repository root:

```sh
make verify-store
make archive-store-local
```

The Companion test suite needs the pinned Python dependencies.  On a Linux
Companion installation, run it with that installation's environment rather
than installing packages into the system interpreter:

```sh
make verify-linux ROVER_OPS_PYTHON="$HOME/.local/share/rover-ops/.venv/bin/python"
```

Both commands place generated output in `.build/` beside the checkout.  If
the checkout lives on an external development drive, so do DerivedData and
the unsigned archive.  `archive-store-local` intentionally uses no signing
identity and is not uploadable.

Confirm the archive reports both `arm64` and `x86_64`, the bundle identifier
`com.andrewtucker.roverops.store`, and an empty signing identity.  The app's
offline demonstration must also be exercised according to
`RoverOpsStore/APP_REVIEW_DEMO.md`.

## Before a TestFlight or App Store upload

1. In Xcode, select the account holder's Apple Developer team and replace the
   development bundle identifier with the registered production identifier if
   it differs.
2. Create a distribution archive using Xcode with App Sandbox still enabled;
   do not add a network-server entitlement, arbitrary transport exception,
   shell/SSH capability, or bundled Linux/ROS/RTAB-Map component.
3. Increment the build number, validate the archive, and upload it from the
   Organizer using the account holder's App Store Connect account.
4. Provide the reviewer with the offline-demo steps.  The product metadata
   should describe Rover Ops as a robotics utility, not a social application.
5. Declare the limited local-network use truthfully in App Store Connect:
   it is optional pairing to an operator-enabled Linux Companion and the
   client performs readiness reads only.

Signing certificates, provisioning profiles, Apple credentials, and App Store
Connect submission stay outside this repository.
