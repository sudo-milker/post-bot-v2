# Database schema

Authoritative migrations are [001](../src/post_bot_v2/migrations/001_content.sql) and
[002](../src/post_bot_v2/migrations/002_approvals.sql). No legacy tables are imported.

| Table | Columns / purpose |
| --- | --- |
| `schema_migrations` | Filename/version primary key and SHA-256; created by the migration runner |
| `posts` | UUID; title; caption; JSON variations/categories/tags; state; revision; approved revision/time; current image; timestamps |
| `images` | UUID; owning post; original/rendition/thumbnail checksums; source MIME; prepared dimensions; three byte sizes; created time |
| `caption_keys` | Globally unique normalized text hash mapped to its owning post |
| `approvals` | Immutable post/revision snapshot JSON and approval time; unique post/revision |
| `connection_checks` | Timestamp, connected boolean and sanitized result JSON; newest 100 plus last success |

The composite current-image foreign key references `images(id,post_id)` so an image
cannot be assigned to a different owner. Each image's original checksum and rendition
checksum may repeat across posts and historical versions after migration 004. Each upload
has its own image UUID/files; replacing one post’s image cannot change another post.
Historical images are retained after replacement.

JSON columns have `json_valid` constraints; structure/limits are validated by the API.
State and positive revision constraints are enforced in SQLite. Approved state requires
a current image, non-null approval timestamp, and approval revision equal to the content
revision. Writes are transactional; the API requires optimistic revision checks.

Timestamps are UTC ISO-8601. Scheduling and publication use migration 003 below.
Future migrations must be additive/reviewed; never edit a deployed migration. Startup
refuses unknown/newer or checksum-modified migrations. Restore validates the installed schema.
## Automation schema (migration 003)

`posts.enabled` gates pool membership independently from legacy editorial states. New posts
start disabled until their controller save completes; migration preserves existing content.
`automation_settings` holds the singleton paused schedule, weekdays/times, revision,
cooldown, pause reason and worker heartbeat. `schedule_claims.slot_key` is unique per local
date/HH:MM, including DST fallback and schedule edits.

`rotation_cycles` and ranked `rotation_entries` preserve shuffled progress.
`publication_attempts` holds immutable content/image snapshots, scheduled/actual timing,
manual/automatic source, status, sanitized error and Facebook receipt. A partial unique
index allows one unresolved claim/send/uncertain outcome. `rotation_events` independently
records successful consumption. `publication_resolutions` retains explicit operator
attestations without overwriting the original attempt outcome. See AUTOMATION.md.

## Reusable images (migration 004)

Rebuilds images without global source/rendition checksum uniqueness. Preserves every
existing row, image ID, ownership foreign key and file; adds a non-unique post/checksum
index. Older schema-003 binaries reject this schema: rollback requires restoring a
verified pre-migration backup into a new directory with the old image.

## Optional images (migration 005)

Rebuilds publication_attempts allowing null image ID and checksums for explicit text-only
posts. Preserves all snapshots, indexes and history relationships. Attached media retain
the same integrity checks. Older schema-004 releases require a restored pre-migration
backup in a new directory for rollback.
