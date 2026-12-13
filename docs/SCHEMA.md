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
checksum are globally unique. Historical images are retained after replacement.

JSON columns have `json_valid` constraints; structure/limits are validated by the API.
State and positive revision constraints are enforced in SQLite. Approved state requires
a current image, non-null approval timestamp, and approval revision equal to the content
revision. Writes are transactional; the API requires optimistic revision checks.

Timestamps are UTC ISO-8601. Scheduling and publication tables do not exist yet.
Future migrations must be additive/reviewed; never edit a deployed migration. Startup
refuses unknown/newer or checksum-modified migrations. Restore validates the installed schema.
