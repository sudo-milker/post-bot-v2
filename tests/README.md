# Tests

Tests use temporary storage, generated synthetic images/captions, and mocked Facebook
responses. No test uses a real credential or sends a real Facebook publication request.
Run `python -m pytest -q`; native ARM64 validation uses `Dockerfile.test`.

## Current production scope

The suite retains compatibility coverage for the original foundation schema/APIs, including
historical approval and bundle records. These do not describe the owner-facing workflow.
Production controller tests cover one title/body/image, an enabled pool flag and draft
saving, with retired routes denied by the admin proxy. Automation tests cover the persistent
scheduler and real adapter protocol through mocked responses only; production stays locked
and paused. The 100-post cycle, DST, concurrency, unknown outcomes, idempotency, reconciliation,
worker lock, corruption and backup tests are in test_automation*.py. See AUTOMATION.md.
