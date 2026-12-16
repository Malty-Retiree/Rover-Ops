# Store source and license inventory

This inventory describes the macOS Store archive boundary. It is a release
record, not a substitute for a legal review.

## Store archive contents

| Component | Included in Mac App Store archive? | Licensing/source note |
| --- | ---: | --- |
| Rover Ops SwiftUI Store client | Yes | Project source; repository-wide outbound license has not yet been selected |
| Apple frameworks: SwiftUI, Foundation, Security, CryptoKit | Yes, as system frameworks | Supplied by macOS/Xcode; not vendored in this repository |
| RTAB-Map / RTABMap.app | No | Optional, separately installed external application; see `THIRD_PARTY_POLICY.md` |
| ROS and rover-control binaries | No | Linux-side functionality only; not part of this Store target |
| Python packages | No | Linux Companion dependencies; not packaged in the Store archive |

## Linux Companion dependency record

The current Linux requirements list `websocket-client==1.9.2` and
`cryptography==51.0.1`; optional communications tooling lists
`ggwave==0.4.3`. Their exact licenses, notices, and source distributions must
be retained with any Linux package/repository release that distributes them.
They do not create a bundled dependency in the submitted macOS archive.

## Open-source publication blocker

This repository currently has no root `LICENSE` file. Before advertising the
whole repository as reusable open-source software, the copyright holder must
choose and add an outbound license and any required notices. Do not imply that
the project is GPL, MIT, Apache-2.0, or another license until that decision is
made and recorded.

## Archive inspection gate

For each submission archive, verify that it contains no RTAB-Map executable,
framework, resource, installer, downloader, ROS component, Linux runtime,
SSH executable, or third-party cryptographic runtime.
