# Automatic Facebook publishing

Post Bot V2 0.4 runs a scheduler thread inside its existing single-worker backend container.
It needs neither the admin application, a PC nor a browser to run. No additional service,
queue server, domain or public endpoint is introduced. SQLite contains schedules, claims,
shuffled cycles, exact publication snapshots and independent rotation events.

## Activation boundary

Production is deployed with `POST_BOT_V2_ENABLE_LIVE=false` and persistent automation paused.
The live gate is a protected host setting and cannot be changed through a browser/API.
Only a separately authorized controlled Facebook test may change it. The database controls
enable/pause; the legacy automation environment flag must remain false. Editing a paused
schedule is permitted while live publication is locked, but enabling or manual publication
is rejected without making a Graph write. Startup also pauses an enabled schedule when
the live gate is locked, preserving its days/times.

After future live authorization, the owner may enable/pause automation from Marketing.
A pause prevents new claims and cancels claims still preparing. A request already committed
as sending may complete and is retained accurately. There is no automatic retry of an
ambiguous send, and no successful publication during the implementation/verification phase.

## Schedule semantics

Timezone is always America/Chicago, using pinned IANA tzdata. Monday is 0 and Sunday 6.
Configure up to seven weekdays and 24 distinct HH:MM times; days/times are normalized and
persisted with a revision. PUT requires If-Match. An enabled schedule requires both days
and times. Existing configured times persist through restarts, updates and backups.

Spring-forward wall times that do not exist are skipped. Fall-back repeated times use
only the first occurrence. Each local date/time has one durable unique slot key, independent
of schedule revisions, preventing repeated slots and clock rollback duplicates. The worker
polls every two seconds and persists a heartbeat at most every 30 seconds.

Startup begins with the current time; it does not replay missed slots. Schedule changes
use their commit time as the lower boundary. A running worker may claim a due slot within
30 seconds; late slots are skipped. A long-running publication never produces a burst of
catch-up advertisements. Paused/empty slots and slots skipped during cooldown do not produce
fake publication attempts or consume successful rotation entries. Actual rejected Graph
requests are recorded as failed publication attempts.

## Reusable pool and rotation

Eligible posts are enabled, non-archived and have a nonempty body. Images are optional.
Posts without an attachment publish text-only through the Page feed edge; attached images
must remain intact and use the photo edge. Corrupt attached media never silently falls back.
Original, prepared JPEG and thumbnail checksums are validated. Prepared uploads are capped
at 4 MiB conservatively; no text-only fallback exists. Content edits retain immutable old
image versions. New API-created posts begin disabled; the controller activates them only
after completing its multi-request save. Existing posts retain their enabled flag through
migration. Saving an active post disables it before edits and re-enables it only after the
complete body/image save succeeds. A partial or ambiguous save remains disabled pending review.

Each cycle stores shuffled eligible IDs and ranks. Successful entries are consumed once;
all currently eligible posts must succeed before another cycle begins. New eligible IDs
join the unfinished cycle. Disabled, incomplete and archived posts are skipped; re-enabled
ones retain their existing cycle progress. Editing a consumed post does not replay it in
that cycle. At a cycle boundary, the first item differs from the last successful item when
more than one eligible post exists. With one eligible item, repetition is unavoidable.

Failed attempts do not consume a successful entry and move to the end of the unfinished
queue. Persistent cooldown skips future slots until the rate limit has elapsed. Existing
stored primary/alternative captions rotate according to successful per-post entries;
no variation, category, tag, approval or import/export controls are reintroduced.

## Transactional publication protocol

One OS file lock permits one scheduler owner. SQLite BEGIN IMMEDIATE and a partial unique
index permit only one unresolved claim/send globally. An attempt and immutable title/body,
post revision, image UUID/checksums, variation index, source, cycle and scheduled UTC time
are committed before any external write. A dispatch owner token prevents duplicate senders.

Before sending, read-only Graph verification must identify Page 1356314250905636. Known
missing publishing permissions fail closed; unsupported permission/expiry metadata stays
unknown. Recheck enabled/state/revision/image identity and freshly verify media bytes after
preflight. Commit sending state, then make exactly one authenticated multipart photo POST
to the expected Page, pairing caption with the prepared JPEG. No browser sees its token.
Do not use a text-only or multi-step unpublished-photo fallback.

Persist success/failure/uncertain outcome, sanitized error code, Facebook ID and available
permalink. Use Facebook created_time when returned; otherwise label the server's successful
acknowledgment time as publication confirmation rather than an exact Facebook timestamp.
Rotation success is recorded transactionally and separately from publication history.
Archived/edited originals do not alter historical snapshots.

Rate-limit errors honor bounded Retry-After or a one-hour default cooldown. Definite
connection setup failures are failures with cooldown. Lost responses, write/read transport
errors, malformed successful receipts and server errors are uncertain: pause and hold all
new claims. No automatic retry follows. Clear permission/credential failures also pause.
An empty pool is normal and skips its slot.

After a crash, a claim not marked sending fails as interrupted-before-dispatch. A sending
attempt becomes uncertain and pauses automation. History exposes owner reconciliation:
inspect the exact content on Facebook, then explicitly record published/not-published with
an audit note and publication ID when published. This does not resend or alter the original
uncertain outcome. Confirmed published outcomes consume rotation; not-published outcomes
do not. Automation stays paused until separately enabled. Reconciliation is an operator
attestation, not an automated proof or an editorial approval.

## Private REST additions

- GET /v1/automation: schedule revision, pause/lock state, worker status, next actual/configured
  slot, eligible count, cycle progress, last attempt and recent sanitized errors.
- PUT /v1/automation: `{enabled, weekdays, times}`, with If-Match; missing/stale revisions fail.
- PUT /v1/posts/{id}/enabled: `{enabled}`, with If-Match. GET posts supports enabled filtering.
- GET /v1/publications: immutable attempt snapshots and reconciliation, limit 1–100/offset.
- POST /v1/publications/{id}/resolution: explicit owner-attested outcome and audit note.
- POST /v1/posts/{id}/publish: optional server-only controlled test convenience; requires
  live gate and UUID Idempotency-Key. Repeated keys return the same attempt, never resend.
  The dashboard does not expose this optional manual route; automation is the primary flow.

Existing bearer authentication and browser-Origin rejection apply. The admin proxy adds
owner sessions, CSRF, route allowlisting, safe errors and bounded transport. Internal owner
tokens are omitted from history responses. No app secret or token-debug credential is added.

## Persistence, migration and rollback

Migration 003 adds enabled flags, settings, schedule claims, rotation cycles/entries/events,
publication attempts and resolutions. Existing records and immutable images are preserved.
Normal content backups already include the entire SQLite database and registered media,
so they preserve schedules, history and cycle progress; the process lock is not restored.

Before deployment take and actually restore a verified pre-migration backup. Schema-002
images reject schema-003 stores. An incompatible rollback must restore with the previous
image into a NEW directory and point only the backend to it; never overwrite the upgraded
store. Preserve it for recovery of any newer legitimate records. The business application
rollback is independent and preserves its persistent volumes and tunnel.

Use PRODUCTION_WORKFLOW.md and the business application's verified release procedure:
clean committed Git archives, native ARM64 builds/tests, exact OCI revision/source hashes,
protected backups, fresh baseline verification and scoped application switches. Verify live
gate false, automation paused, worker heartbeat/recovery, no new publication attempts,
read-only Page identity, private auth/binding and business record preservation afterward.

## Verification and limits

Tests mock Graph and use isolated synthetic content: at least 100 posts, two complete
cycles, image/caption association, edits, exclusions, late slots, multiple days/times,
DST, restarts, concurrent claims/senders, rate limits, uncertain outcomes, manual idempotency,
reconciliation, checksum corruption, locked activation and backup restoration. No real
publication is used to establish correctness. Live permission to publish remains unproven
until the separately authorized controlled test.

Single worker/replica is supported. The OS clock and IANA timezone data must be maintained.
File metadata caching accelerates eligibility counts; actual dispatch always performs fresh
integrity checks. In-flight requests cannot be recalled. Unknown outcomes require human
Facebook inspection; no attempt is made to guess from similar feed posts.

API references checked during implementation: [Meta Page photos](https://developers.facebook.com/docs/graph-api/reference/page/photos/),
[Graph rate limits](https://developers.facebook.com/docs/graph-api/overview/rate-limiting/).

## Optional images (owner hotfix)

Migration 005 permits null image ID/checksums in immutable text-only attempts. It preserves
existing attempt history, rotation and settings. Image-free posts enter the same unlimited
shuffled pool without resetting progress. When publishing is authorized, the adapter uses
POST /{page-id}/feed with message for text, or /photos with caption/source for an attachment.
Each path makes one write with the same uncertainty/idempotency guards. Live remains locked
and automation paused during deployment. See [Meta Page feed](https://developers.facebook.com/docs/graph-api/reference/page/feed/).
