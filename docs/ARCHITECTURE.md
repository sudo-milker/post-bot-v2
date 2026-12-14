# Backend architecture

Version 0.4 adds the persistent in-process scheduler, shuffled rotation and Facebook adapter
in AUTOMATION.md. Live publishing is locked and automation paused until separately authorized.
The foundation compatibility model below is retained for storage/history; editorial controls,
categories, tags, variation controls, preview and portable-library screens are absent from
the current controller. No approval is required for automated eligibility.

Post Bot V2 serves Blake's PC Repair exclusively. It is an independent Python/FastAPI
backend with SQLite and local media storage. The existing business admin application
provides all operational UI; this repository contains no dashboard.

## Components

One Uvicorn worker in one non-root Linux container serves the versioned REST API.
Its scheduler thread shares the process and database. There is no Redis, external queue,
database service or public image service.
SQLite uses WAL, foreign keys, a busy timeout, and `BEGIN IMMEDIATE` write transactions.
Versioned SQL migrations are applied transactionally on startup; recorded SHA-256 values
detect altered or unknown migrations. They can also be applied offline with the CLI.

Runtime data contains `content.sqlite3` and `media/<image-uuid>/{original,rendition,thumbnail}`.
Credentials are separate files mounted read-only outside this tree and are never backed
up by the content backup utility. All content initially starts in draft state.

## Content, revisions, and images

Each post has a title, primary caption, up to ten alternative captions, service categories,
tags, a revision, and draft/approved/archived state. Each image has exactly one owning
post. Composite foreign keys prohibit attaching another post's image. Source and prepared-image checksums validate integrity, but do not
restrict image reuse. Multiple posts may upload identical bytes into independently owned
immutable image records/files, so replacement and archival remain isolated. Caption hashes normalize Unicode, whitespace and case
to prevent duplicate primary or alternative text across posts.

Every content or image change increments the revision and returns the post to draft,
clearing its current approval. Exact no-op content updates and identical healthy current
image reuploads preserve the revision. Approvals bind to the entire revision, including
all caption alternatives and the dedicated image. An immutable approval snapshot preserves
the approved content/image metadata even after later edits. Title, category and tag changes
also require renewed approval. Archival is a soft deletion and preserves history.

Image input is limited to single-frame JPEG, PNG or WebP, 10 MiB and 20 megapixels, with
200–10,000 pixel dimensions. Only those decoders are enabled. Orientation is normalized,
alpha is flattened on white, and pixel-only JPEG publishing/thumbnail renditions strip
source metadata. Originals remain private. Publishing renditions fit within 2048 pixels;
thumbnails fit within 320 pixels. One image decode runs at a time per process. Files are
written atomically before the owning transaction commits. Replaced images remain immutable.
An interrupted process may leave unregistered orphan files; they are not served or included
in backups. Automated orphan reclamation is future work.

Preview returns the selected exact caption, content revision, image identity and checksums,
plus content blockers. Missing or checksum-invalid original/rendition/thumbnail files block
approval and content readiness. `publish_ready` is always false: publishing is not implemented.
Future publishing must consume this same prepared payload, without selecting a different image.

## API boundary and observability

All routes except minimal `/healthz` require a file-backed, random bearer key. Authentication
runs before body parsing. Browser Origin requests are rejected; there is no CORS grant or
cookie authentication. The future admin server will proxy content/media to authorized users
without exposing the backend credential or Facebook token. See [API](API.md) and
[networking](NETWORKING.md).

Bodies, including chunked requests, are capped at 32 MiB before parsing. Validation responses
do not echo input. Mutations and catalog exports acquire a shared single-request permit
before reading bodies, bounding concurrent upload/import/export memory. Uvicorn limits
overall request concurrency to four; callers must handle transient 503 responses. Access events
contain only generated request IDs, method enums, route
templates, status codes and duration. They omit raw paths, query strings, headers, client
addresses, captions, credential values and exception representations. Uvicorn access logs
are disabled in the container command. Readiness checks database/schema integrity, writable
storage and a small free-space reserve; it does not imply Facebook publishing permission.

Read-only Facebook checks use an Authorization header and fixed Graph API GET endpoints.
Only allowlisted identity/permission summaries are persisted. Startup does not contact
Facebook. The backend cannot publish because it has no publication implementation or route.

## Boundaries for later work

No legacy schema/code is imported. No publishing history table is invented before the
publication state machine exists; approval history and connection-check history exist now.
Scheduling, content cooldowns, publication attempts, duplicate-publication reconciliation,
admin UI integration and additional platforms remain separate implementation phases.
