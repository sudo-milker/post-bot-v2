# Tests

Tests use temporary storage, generated synthetic images/captions, and mocked read-only
Facebook responses. No test uses a real credential or calls a publishing endpoint.
Run `python -m pytest -q`; native ARM64 validation uses `Dockerfile.test`.

## Current production scope

The suite retains compatibility coverage for the original foundation schema/APIs, including
historical approval and bundle records. These do not describe the owner-facing workflow.
Production controller tests cover one title/body/image, an internal preset tag and draft
saving, with retired routes denied by the admin proxy. No publisher/scheduler is implemented.
