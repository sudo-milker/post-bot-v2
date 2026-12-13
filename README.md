# Post Bot V2

Post Bot V2 is a new, standalone social publishing backend exclusively for Blake's PC Repair.
It will be controlled by the existing business admin dashboard through an authenticated,
server-to-server API. Facebook is the first publishing destination.

## Project status

Phase 2 implements a private FastAPI/SQLite content backend, dedicated image storage,
revision-aware approvals, bulk import/export, backup/restore tools, and read-only Facebook
verification. Publishing and scheduling do not exist in this phase. No persistent
production service or admin integration has been installed.

The project has independent Git history and imports no legacy application code or databases.

## Intended responsibilities

- Store marketing posts, platform captions, and approval state.
- Associate every individual marketing post with its own dedicated image.
- Store original images and validated publishing renditions.
- Schedule approved posts and rotate content without unnecessary repetition.
- Publish to the intended Facebook Page and preserve an immutable publishing history.
- Expose a secure API to the existing business admin dashboard.

Additional platforms may be evaluated later. Multi-business support and a standalone
operational dashboard are outside the project scope.

## Repository layout

```text
docs/                 Architecture, API, schema, review and operations instructions
src/post_bot_v2/       API, storage, media, migrations, Facebook verification and CLI
tests/                Isolated synthetic fixtures and mocked Facebook requests
compose.yaml          Optional hardened single-container deployment (restart disabled)
compose.facebook.yaml Optional single-file read-only Facebook credential mount
.env.example          Disabled, placeholder-only configuration
```

Read [AGENTS.md](AGENTS.md), [the architecture](docs/ARCHITECTURE.md), and
[the implementation roadmap](docs/ROADMAP.md) before development.
Deployment-specific addresses, credentials, customer data, and retirement archives must
remain outside this public repository.

See [local review](docs/LOCAL_REVIEW.md), [the API contract](docs/API.md),
[the database schema](docs/SCHEMA.md), [networking](docs/NETWORKING.md), and
[operations and rollback](docs/OPERATIONS.md). The library starts empty. There are no
seed commands, public media URLs, operational HTML pages, or social publication routes.
