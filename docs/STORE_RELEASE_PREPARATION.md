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

## App Store Connect handoff

Before submitting the first macOS version, the account holder completes these
items in App Store Connect:

1. Create the macOS app record with the registered bundle identifier and a
   truthful Utilities category.  The product is a robotics utility, not a
   social application.
2. Supply a public privacy-policy URL.  The first release should state that
   the Store client has no account, analytics, advertising, social feed, or
   user-generated-content service, and that optional local pairing uses an
   operator-selected Companion address.
3. Answer age-rating and data-collection questions truthfully based on the
   submitted binary.  Do not collect age or identity data for this app unless
   a future feature genuinely requires it.
4. Upload at least one opaque PNG or JPEG Mac screenshot at a supported 16:10
   size: 1280x800, 1440x900, 2560x1600, or 2880x1800.  Show the actual
   readiness interface or its offline demonstration, not a marketing mockup.
5. In App Review notes, state that the app uses an operator-enabled Linux
   Companion only for paired, read-only readiness.  Provide the offline-demo
   steps in `RoverOpsStore/APP_REVIEW_DEMO.md`, so review does not require
   rover hardware, credentials, or a reachable station.
6. Archive in Xcode with the App Store distribution option, validate in the
   Organizer, and upload.  Development-signed archives are useful local
   checkpoints but are not upload artifacts.
