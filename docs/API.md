# API contract for future admin integration

The production controller now uses the simplified workflow in PRODUCTION_WORKFLOW.md:
one title/body/image, an enabled flag and Save draft. Approval, variation, tag,
category, post-preview and import/export controls are retired. Routes/schema below include
foundation compatibility capabilities; retired routes are not exposed by the admin proxy.
No approval is required to save or retain a draft.

Base path: `/v1`. The admin server stores the backend origin and API key privately.
Every request except `GET /healthz` requires `Authorization: Bearer <server-held-key>`.
No credential is sent to a browser. JSON errors use `{"error":"stable_code"}`. Responses
carry `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, and generated request IDs.

Automation, history, enabled flags and gated server-only manual publication are documented
in AUTOMATION.md. Live publication remains locked during this release. GET operations have no network effects;
`POST /v1/facebook/connection/check` explicitly performs read-only Graph API verification.

| Method | Route | Contract |
| --- | --- | --- |
| GET | `/healthz` | Anonymous process liveness only |
| GET | `/readyz` | Authenticated DB/schema/storage readiness; publishing/scheduling false |
| GET | `/v1/openapi.json` | Authenticated machine-readable API schema |
| GET | `/v1/overview` | Counts, recent updated content, taxonomy, storage and cached Facebook status |
| GET | `/v1/posts` | Filters `state`, `category`, `tag`, literal substring `q` (max 200); `limit` 1–100, `offset` >= 0 |
| POST | `/v1/posts` | Create a draft from content JSON; returns 201 |
| GET | `/v1/posts/{id}` | Content/revision metadata, with quoted revision ETag |
| PUT | `/v1/posts/{id}` | Replace content fields, requiring `If-Match` revision |
| PUT | `/v1/posts/{id}/state` | Set draft or archived; requires `If-Match` |
| DELETE | `/v1/posts/{id}` | Soft archive; requires `If-Match`; no physical deletion |
| PUT | `/v1/posts/{id}/image` | Raw image body, not multipart; requires `If-Match` |
| GET | `/v1/posts/{id}/image/{kind}` | Authenticated original, rendition, or thumbnail bytes |
| POST | `/v1/posts/{id}/approval` | Approve current complete revision; requires `If-Match` |
| GET | `/v1/posts/{id}/preview` | Exact caption/image; `variation=0` primary, 1–10 alternatives |
| GET | `/v1/library/export` | Portable JSON page, `limit` 1–20, `offset` >= 0 |
| POST | `/v1/library/import` | Atomic portable bundle import; new rows always draft |
| GET | `/v1/facebook/connection` | Last check plus current credential availability; no Graph call |
| POST | `/v1/facebook/connection/check` | Read-only identity and supported permission verification |

## Content JSON

```json
{
  "title": "Synthetic review example",
  "caption": "Synthetic primary caption.",
  "variations": ["Synthetic alternative caption."],
  "categories": ["console repair"],
  "tags": ["synthetic"]
}
```

Title: 1–200 characters. Captions: 1–5,000 characters each. At most 10 variations,
12 category labels, and 30 tags; labels are 1–64 characters and normalized/deduplicated.
Unknown JSON fields are rejected. Create defaults to draft and cannot request approval
or a pre-existing image ID. UUIDs, revision, state and timestamps are returned by the server.

The admin reads the current revision, then sends `If-Match: "2"` (or `2`) for updates,
image replacement, approval and state changes. Missing header: 428. Malformed header: 400.
Stale revision: 409 `revision_conflict`. Refresh the content and show the conflict to the
admin rather than silently overwriting. Successful mutations return the latest post,
including its revision. Content PUT is a full replacement of the content fields.

Upload `image/jpeg`, `image/png`, `image/webp`, or `application/octet-stream` bytes.
The detected image format is authoritative. Filename metadata is not accepted. The
response contains the current image UUID. API consumers retrieve bytes through the
post-scoped image route. Add `?revision=<preview-revision>` to fail with 409 if content
has changed since the preview; an old caption must never silently display a replacement image.
The future admin must proxy these routes with its normal user
authentication and serve prepared renditions for display, without embedding the bearer key.

Approval checks every required image file/checksum. Caption alternatives are approved
together as part of one revision. A successful approval preserves an immutable snapshot.
Any subsequent content/image edit resets state to draft. An archived post must explicitly
return to draft before approval.

Preview's `content_ready` means the current revision is approved and its image files are
healthy. It is distinct from actual publishing readiness. `publishing_enabled` and
`publish_ready` are always false in Phase 2, with `publishing_not_implemented` as a blocker.

## Portable imports and exports

An export page contains `schema_version: 1`, `posts`, `total`, `offset`, and `next_offset`.
Each entry contains its UUID, content fields and `image_base64` (exact original bytes, or
null for drafts without images). The whole exported page is accepted by import. Export
does not include approvals, credential metadata, tokens, or publishing state. It is not a
full operational backup; use the backup CLI to preserve approval/check history.

At most 20 entries and 20 MiB of decoded originals per page/import are supported, within
the global 32 MiB request cap. Reduce export `limit` if a page is too large. Follow
`next_offset` until null; exports are snapshot-consistent per page, not across multiple
requests. Export during an editing freeze if a multi-page stable catalog is required.

Reimporting exactly matching UUID/content/image entries skips them without changing
their state. A conflicting UUID or duplicate normalized caption rejects the entire bundle
with 409. Identical image bytes on different posts are allowed with independent image IDs. No partial rows/files remain after normal import
failure. Imports never overwrite existing content or restore old approvals. Near-duplicate
wording and perceptually similar images are not detected.

## Facebook status

Results include credential availability, connected status, expected Page ID/name when
verified, checked time, last successful check, sanitized error code, permissions where
the Page-token endpoint supports them, and expiration fields. Permission absence means
unknown, not denied. A successful identity check does not prove publish permission.

Expiration fields remain null when independent token-debug authorization is unavailable.
No app secret or User token is requested in this phase, and the backend does not refresh
or revoke the credential. Connection status is the last explicit check, not continuous
monitoring. Check again before any future authorized release action. A removed/unreadable
credential overrides an older connected status. Summaries retain the latest successful
check even after later failures.

## Integration responsibilities

The existing admin application must enforce its own user authentication, authorization,
CSRF protections and audit attribution before proxying mutations. Reuse a bounded HTTP
client, apply timeouts, and do not log Authorization headers or request/response bodies.
Do not automatically retry a POST creation after an unknown transport result; refresh the
library first. Portable import is the current idempotent bulk path. A general idempotency
key protocol, per-user audit attribution and role-scoped service credentials are future work.
