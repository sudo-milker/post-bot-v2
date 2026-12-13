# Phase 2 validation — December 13, 2026

This phase is a backend foundation review, not production deployment or admin integration.

## Verified

- 35 tests passed on Windows/Python 3.13 and in a native Linux ARM64 container.
- ARM64 tests ran without networking, as non-root, with read-only root storage,
  no capabilities, 512 MiB memory, two CPUs, and isolated temporary fixtures.
- Ruff, compileall, dependency consistency, base Compose and Facebook overlay validation passed.
- Native Windows Uvicorn HTTP startup, authenticated empty-library access, and CLI key
  creation/backup/restore passed. The temporary local process/store were removed.
- Authentication covers content, schema, media and readiness. Origin-bearing browser
  requests are rejected. Input errors and request logs do not echo secrets/content.
- CRUD, filtering, optimistic revisions, independent image ownership, required-image
  integrity, approval invalidation/snapshots, import/export, multi-row import rollback,
  concurrent duplicate insertion, persistence, migrations and backup restoration passed.
- Restore rejected traversal, symlinks, incorrect archive checksums and existing destinations.
- Heavy mutations/exports wait before body buffering; image decoding is serialized.
- An isolated temporary private backend was reached from inside the existing business
  admin container over the existing tailnet: liveness 200, readiness without auth 401,
  readiness with auth 200, and an empty content library 200.
- Read-only Facebook verification identified the intended Blake Page. The Page-token flow
  did not expose permission or expiry metadata, so these remain explicitly unknown.
  The root-only preserved credential was unchanged; a separate group-readable runtime
  copy was mounted read-only for the non-root validation container.
- Installed runtime Python/SQL files were hash-compared with the reviewed local source.
- Graceful shutdown was observed. Temporary containers, credentials, data and remote build
  context were removed. No persistent service/listener or scheduler was installed.
- Host identity/SSH/network/account configuration and the existing business application
  were unchanged; website/admin origin health checks remained successful.

## Measurements

On the ARM64 review host, the final temporary backend used about **48 MiB RAM and 0.09%
CPU** in a short idle sample. The runtime image is about **262 MB**, with a separately
cached test image about **315 MB**; these share layers. They are review artifacts, not
running services or a production release.

A separate isolated 20-megapixel synthetic image preparation completed in about **1.29 s**,
with **384,784 KiB peak process RSS** (about 376 MiB), within the 512 MiB container limit.
That measurement includes generating/decoding the synthetic source and is a single-image
profile, not a sustained concurrency or realistic-photo benchmark.

## Limits and remaining work

- Publishing, scheduling, rotation/cooldowns, publication history and reconciliation are
  deliberately unimplemented. `publish_ready` is always false.
- No admin UI or production service was changed. Cached ARM64 review images remain for review.
- Bearer keys are one service identity; per-user attribution, scoped credentials, a general
  idempotency-key protocol and automatic key rotation are deferred.
- Facebook permission/expiry status is unknown without additional supported authorization;
  identity success alone does not authorize or prove publication capability.
- Content and backups have documented bounded sizes. Deduplication covers normalized exact
  captions and source/prepared image checksums, not semantic/perceptual similarity.
- Backups require an external encryption/off-device retention procedure; no backup timer exists.
- One worker/replica only. Replaced images are retained; automated orphan cleanup is deferred.
- Windows Docker Desktop was unavailable; Docker validation used native ARM64 Linux instead.
- The test client reports one upstream HTTPX deprecation warning; tests pass on both platforms.

Next: review this contract and foundation, then separately authorize private deployment and
the existing admin application's draft/media/approval integration. Keep publishing and
scheduling absent until a later explicitly authorized publishing phase.
