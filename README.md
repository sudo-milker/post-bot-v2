# Post Bot V2

Post Bot V2 is a new, standalone social publishing backend exclusively for Blake's PC Repair.
It will be controlled by the existing business admin dashboard through an authenticated,
server-to-server API. Facebook is the first publishing destination.

## Project status

This repository contains the initial project structure and design direction only.
There is no running application, operational dashboard, publishing integration, or scheduler yet.
It has independent Git history and does not import legacy application code or databases.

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
docs/                 Architecture, implementation sequence, and operations boundaries
scripts/              Future development and deployment helpers
src/post_bot_v2/      Future backend implementation
tests/                Future automated verification
.env.example          Disabled, placeholder-only configuration contract
```

Read [AGENTS.md](AGENTS.md), [the architecture](docs/ARCHITECTURE.md), and
[the implementation roadmap](docs/ROADMAP.md) before development.
Deployment-specific addresses, credentials, customer data, and retirement archives must
remain outside this public repository. No dependency installation or startup command is
defined until the initial implementation is approved.
