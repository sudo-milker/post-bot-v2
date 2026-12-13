# Architecture direction

## Boundary

One business, one standalone backend, and an existing external admin dashboard.
The backend will run on a Raspberry Pi. Production topology and host identifiers are
private operational configuration, not repository content.

The admin server will call the backend over a restricted network connection with
transport protection and server authentication. Credentials stay on the servers.
The authentication mechanism, request authorization, idempotency contract, and network
restrictions must be agreed before exposing any API endpoint.

## Responsibilities

The backend owns content metadata, original media, publishing renditions, approval
revisions, scheduling, rotation, publishing attempts, and publishing history.
The existing admin dashboard owns the human-facing content management experience.

A content entry has its own dedicated marketing image. Caption variants belong to
that content entry and are not unrelated duplicate library rows. Approval must bind
to a particular caption/image revision. Editing approved material requires review again.

Publishing history must capture the exact caption, selected variation, media revision
and checksum, destination identity, source, timestamps, result, and platform identifiers.
History remains meaningful after content edits or archival.

## Publishing behavior

Facebook is the first adapter. Preview, selected-post manual publication, and automatic
scheduling share one payload preparation path. Image-required posts are held if their
image is missing or invalid. They never silently fall back to text-only publication.

Claim work transactionally. Use idempotency controls and prevent concurrent duplicate
claims. An ambiguous platform response requires reconciliation rather than blind retry.
Start with live publishing and automatic scheduling disabled.

Rotation must eventually account for content identity, caption variation, topic spacing,
and configurable repetition windows. A recurring rotation and an individually scheduled
publication are separate concepts.

## Decisions deferred to implementation

- API framework, authentication protocol, and deployment packaging.
- Database choice, schema, migration tool, and job execution model.
- Media upload protocol, rendition formats, and storage limits.
- Scheduling policy, cooldowns, and operational alerting.

No legacy database or code migration is planned. Securely preserved Facebook credentials
are the only legacy authorization material intended for possible future reuse; their
presence does not authorize publication.
