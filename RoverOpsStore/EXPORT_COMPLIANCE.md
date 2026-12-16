# Rover Ops — export-compliance handoff

The macOS Store client uses Apple's system security frameworks for HTTPS,
certificate validation, SHA-256 hashing, and Ed25519 request signing when an
operator chooses to pair a local Companion. It does not include a custom
encryption implementation, VPN, anonymous-routing service, or cryptographic
library distributed inside the Store bundle.

## Submission instruction

The Account Holder must answer App Store Connect's export-compliance questions
for the exact archive being uploaded. Do not copy an answer from a prior app
or assume an exemption without checking the current App Store Connect wording.

Record the final answers, archive build number, and submission date in the
release record. If App Store Connect requests an `ITSAppUsesNonExemptEncryption`
declaration or an export-compliance document, use the current Apple guidance
and obtain legal/export advice where needed.

## Evidence for the reviewer

- The Store target links Apple-provided `CryptoKit`, `Security`, and
  `Foundation` frameworks.
- The App Sandbox permits only outbound client networking.
- The Store target ships no Linux Companion Python environment and no
  third-party cryptographic runtime.
