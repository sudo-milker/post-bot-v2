# Production workflow

The owner approved production deployment of the simplified Marketing controller.
Local development happens on the owner's PC; GitHub main is the release source of truth.
Observe current production each time through existing SSH/Tailscale access, record drift,
and integrate approved changes without reverting unrelated application work.

The operational post is one internal title, one body and one dedicated image. Its single
tag is internal filtering metadata (PC, Laptop, Console, HDMI repair, General), never
an automatic hashtag or appended body text. Save draft completes editing. The controller
does not expose approvals, variations, categories, post previews or import/export.
Historical schema and foundation APIs remain compatible for existing storage/maintenance;
they are not a requirement for the simplified workflow. The admin proxy denies retired
approval, preview and portable-library routes. No schema rewrite or data deletion is needed.

There is no Facebook publisher or scheduler. Identity verification remains read-only.
Do not infer publication permission from successful Page identity verification.

## Release

1. Fetch GitHub; verify clean branches and actual running revisions, source pointers,
   configuration fingerprints, image identity, storage, health and rollback availability.
2. Run source checks and native isolated ARM64 tests. Review tracked/staged files for
   secrets, runtime data and private infrastructure values. Commit and merge to main.
3. Back up database/media with the maintenance CLI. Verify the trusted archive checksum
   and restore into a new isolated directory. Preserve protected configuration separately.
4. Build from a clean archive of the exact main commit, pinned base/dependencies and OCI
   revision label. Record archive/image hashes and run the native offline test image.
5. Copy clean source to a new immutable release under the existing deployment directory.
   Retain the preceding image, protected runtime configuration, release pointer and backup.
6. Change only this service's image tag/current pointer and start its existing systemd
   unit. That unit waits for the existing Tailscale address; Compose starts only the API.
7. Verify readiness, private-only binding, runtime UID/read-only credential mounts, Page
   identity, exact revision, resource usage and restart configuration. Never reboot
   shared infrastructure merely to validate configuration.
8. Deploy the corresponding business controller using its own verified release procedure.
   Only its admin runtime receives the backend origin and read-only service-key mount.
   The browser uses the owner/CSRF-protected same-origin proxy.

## Acceptance and rollback

Use a unique, clearly marked temporary synthetic post and image, through the actual admin.
Check body/tag separation, save/edit/image replacement, retrieval, persistence across an
API container restart, archival, unauthorized access, outage isolation and responsive UI.
Remove only the recorded test UUID and its owned media after validation; never restore
an old catalog over concurrent legitimate content. Record any scoped maintenance cleanup.

Rollback stops only this API, selects the immediately preceding compatible source/image
and protected runtime configuration, then starts the existing unit and verifies readiness.
Keep persistent storage. For an incompatible schema rollback, restore a matching verified
backup into a new absent directory and change only this service's data path. Never overwrite
the original store or run down migrations. See OPERATIONS.md and PRIVATE_RELEASE.md.

Runtime files, logs, secrets, content, manifests with private host values and backups stay
outside Git. No manual edits to deployed application source are permitted. Future sessions
must compare main, OCI labels and source pointer before and after every deployment.
