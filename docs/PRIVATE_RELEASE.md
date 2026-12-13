# Phase 3 private release

The approved Phase 2 foundation is the base of the first private persistent release.
Phase 3 adds authenticated overview counts/taxonomy/recent updates, literal library search,
strict revision header parsing, revision-pinned media retrieval, and an authenticated
Docker readiness probe. These are backwards-compatible additions to `/v1`.

Build from a clean Git archive of the selected full revision, with the pinned ARM64-capable
base digest and `requirements.lock`. Label the image with `org.opencontainers.image.revision`,
record the source archive SHA-256 and image ID, and run the synthetic offline ARM64 suite.
Do not include runtime configuration, data, media, backups or credentials in the build context.

Use `compose.yaml`, `compose.facebook.yaml` and `compose.production.yaml`. Store the
immutable release under the designated deployment directory and select it with a `current`
pointer. Protected host configuration supplies image revision, existing tailnet bind IP,
storage path and individual read-only credential files. Runtime UID/GID is 10001.
Keep the root-only Facebook master unchanged and mount a separately protected runtime copy.

The explicit production overlay enables `unless-stopped` recovery; Docker must already be
enabled at boot. The application-specific systemd unit waits for the configured existing
tailnet address before Compose startup, avoiding a Docker/Tailscale boot ordering race.
It only controls this backend and retries failed starts. Docker handles exited-process
recovery after startup. Verify recovery without rebooting unrelated services.
Install the stdlib-only host startup module as a protected host helper independently of
the `current` source pointer, so a compatible image/source rollback retains boot control.
Docker's readiness probe checks storage/schema through the authenticated `/readyz` endpoint.
An unhealthy-but-running process is reported unhealthy; restart policies restart exited
processes, not arbitrary unhealthy containers. Investigate health failures rather than
installing an indiscriminate restart loop.

Keep content backups in protected storage outside source. Use a maintenance container
with only data/backup mounts, never credentials, to create the consistent archive. Validate
restoration into a new isolated directory and retain the original store. Schedule/retention
and encrypted off-device copies must be managed explicitly; no publishing scheduler exists.

Inspect existing tailnet restrictions, verify connectivity from the real admin container,
and verify both LAN and public-interface denial. Do not change shared tailnet grants merely
to install the app. A broad existing tailnet policy means bearer authentication is the
application authorization boundary; further per-node grants require a separately scoped review.

Business admin integration is local review only. Synthetic editing tests must use an
isolated backend store, and the deployed production library must remain empty.
No publication, automation or scheduling capability is added by this release.
