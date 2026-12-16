# Store-client architecture

## Product boundary

Rover Ops is delivered as two cooperating products:

```text
Sandboxed macOS / iPadOS Rover Ops client
        | authenticated, encrypted local-network Companion API
Linux Rover Ops Companion station
        | reviewed rover transport and hardware integrations
Waveshare rover
```

The Store client is a user-facing companion, not a rover-side installer or a
terminal wrapper. It must not launch `/usr/bin/ssh`, install software, access
an arbitrary host key store, execute RTAB-Map, or embed third-party mapping
applications. Those functions either belong to the Linux station or remain
outside the Store edition.

## Store-client scope

- Pair with a user-approved Rover Ops Companion station.
- Display reviewed profile, readiness, and safety state.
- Send only API operations that the paired station advertises and that the
  operator explicitly confirms.
- Import user-selected local files for supported offline review.
- Offer a deterministic no-hardware demonstration mode for App Review.

The Store client has no social feed, public sharing, user discovery, comments,
or user-generated-content distribution. It must be submitted as a robotics
utility with no social-media capability.

## Release gates

Before App Store submission, all of the following must be true:

1. The Store target runs with App Sandbox enabled and only documented,
   least-privilege entitlements.
2. Its network client accepts only the authenticated Companion protocol; no
   direct SSH process, `SSH_ASKPASS`, shell command, or system-wide installer
   remains in the target.
3. The Store bundle contains no RTAB-Map code, executable, framework,
   downloader, or automatic application launcher.
4. App Transport Security exceptions are removed or individually justified and
   tested; broad arbitrary-load permission is not accepted as a release state.
5. A clean-account test validates pairing, revoked pairing, offline behavior,
   privacy prompts, and demo mode.
6. Source provenance, licenses, notices, SBOM, privacy policy, App Store
   metadata, screenshots, export-compliance answers, and review notes are
   complete.

The present direct-macOS control build is a development product. It is not the
Store target and must not be submitted as one.
