# Changelog

## Rover Ops 0.10.1 — 2026-12-04

- Added a guided installer with core, communications, and developer-tool selections.
- Made GGWave optional and visible as an unavailable add-on instead of an installation blocker.
- Added dependency manifests, selected-file compilation, and an install manifest for repeatable station setup.

## Rover Ops 0.10.0 — 2026-12-04

- Published the unified macOS and Linux Rover Ops source baseline.
- Added portable Linux station settings, a configuration example, and a read-only station/rover readiness check.
- Added in-dashboard **Connect a new rover** settings for the normal Waveshare AP-to-network handoff.
- Documented supported hardware, first-run workflow, contribution boundaries, and security reporting.
- Preserved the guarded manual-mapping path: no automatic arming, reconnection, or autonomous Explore was added.
- Added a public-safe Debian installer and made station deployment target explicit instead of assuming a private host.
- Added product version reporting, a local health endpoint, and a partner overview suitable for a Waveshare review.
- Removed the personal rover address from new-station defaults and corrected the readiness check so an uninstalled service is reported as a check.
- Reorganized operator documentation under stable names and moved dated session records into `docs/archive/`.
- Made installation guided and profile-aware: core operations are always installed, communications and developer tools are selectable, and GGWave failure no longer blocks the base station.
