# Companion pairing protocol, version 1

This is the required protocol boundary between future sandboxed Store clients
and the Linux Rover Ops Companion. It deliberately supersedes the development
client's direct SSH path; it does not expose the current localhost API to a
LAN unchanged.

## Security properties

- The Companion binds its paired-client listener only after an operator enables
  remote Companion access locally.
- Remote traffic uses TLS 1.3 or later. A client pins the Companion's
  certificate fingerprint during pairing and rejects a changed identity.
- Pairing needs a short-lived, single-use code displayed by the local Companion
  operator. Discovery alone never authenticates a client.
- Each successful pairing creates one device identity with explicit scopes.
  Initial mobile and Store-client scope is `readiness.read` only.
- Pairings can be listed and revoked locally. Revocation takes effect before
  the next request; no bearer token is accepted without the paired device
  identity.
- The station remains the only component permitted to use rover credentials or
  hardware transports. Pairing cannot grant new rover authority.

## Initial API surface

The first paired-client release is read-only:

| Scope | Operations |
| --- | --- |
| `readiness.read` | station version, selected profile, onboarding state, probe evidence, platform facts, capability/safety summary |

No motion, mapping, credential, configuration, shell, file-system, RTAB-Map,
or arbitrary rover-command endpoint is part of pairing version 1. Any future
control scope requires a separate audited protocol revision, explicit operator
approval at both client and station, and safety review.

## Pairing sequence

1. On the Linux Companion's local UI, the station operator explicitly enables
   pairing and receives a short-lived pairing code plus station fingerprint.
2. The macOS/iPadOS client asks the user to enter or scan both values, presents
   the fingerprint for confirmation, and establishes a TLS connection.
3. Client and station exchange public device keys. The station records the
   client display name, public key, creation time, and `readiness.read` scope.
4. The client stores only its private device key and pinned station identity in
   its sandboxed Keychain/container.
5. Every later request is authenticated with the paired client's Ed25519 key,
   a timestamp, and a single-use nonce; authorization is checked against the
   station's local pairing record.

## Failure behavior

- Expired, reused, malformed, or rate-limited codes fail closed.
- A TLS identity mismatch, revoked client, unavailable station, or scope denial
  presents a non-actionable status; it does not retry privileged requests.
- No pairing operation starts a rover connection, accepts an SSH host key,
  alters profile evidence, starts mapping, or arms a motor guard.
