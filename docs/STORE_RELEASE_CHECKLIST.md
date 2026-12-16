# Mac App Store release checklist

Use this checklist for each macOS App Store submission. It applies only to the
sandboxed `RoverOpsStore` target, not the separately distributed Linux
Companion or development control tools.

## Engineering gate

- [ ] Update `MARKETING_VERSION` and `CURRENT_PROJECT_VERSION` for this upload.
- [ ] Run `make verify-store`.
- [ ] Run `make archive-store-local`.
- [ ] Run `./scripts/audit_store_archive.sh` against the generated archive.
- [ ] Confirm the audit reports `arm64` and `x86_64`, bundle ID
  `com.andrewtucker.roverops.store`, sandboxed outbound-client access only,
  and no RTAB-Map, ROS, SSH, Python, or embedded framework.
- [ ] Exercise **Use offline demonstration** using
  `RoverOpsStore/APP_REVIEW_DEMO.md`.
- [ ] Create a fresh, distribution-signed archive in Xcode Organizer. The
  unsigned local archive is verification evidence, not an upload artifact.

## Submission material gate

- [ ] Review `RoverOpsStore/APP_STORE_METADATA.md` against the submitted UI.
- [ ] Publish `RoverOpsStore/PRIVACY_POLICY.md` at a stable public HTTPS URL
  and enter that URL in App Store Connect.
- [ ] Paste the current `RoverOpsStore/APP_REVIEW_NOTES.md` into Notes for
  Review.
- [ ] Answer the current export-compliance questions using
  `RoverOpsStore/EXPORT_COMPLIANCE.md`; record the final response for this
  exact archive.
- [ ] Provide at least one accurate 16:10 Mac screenshot showing the app in
  use; do not use a title card or hardware-dependent screen that reviewers
  cannot reach.
- [ ] Complete App Store Connect data-collection and age-rating questions from
  the submitted binary. The app is a robotics utility and has no social feed,
  accounts, advertising, or user-generated-content service.

## Publisher decisions still required

- [ ] Choose and add the repository's outbound open-source license before
  representing the source as reusable open-source software.
- [ ] Decide whether to retain the temporary review branch after merging.

## Release record

Record the following alongside each upload:

| Item | Value |
| --- | --- |
| Version / build | |
| Archive SHA-256 | |
| Audit date / operator | |
| Privacy-policy URL | |
| Export-compliance response | |
| App Store Connect build number | |
| Review submission date | |
