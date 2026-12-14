# Operations, deployment and rollback

## Current operational boundary

Phase 3 authorizes the persistent private backend, using the explicit production overlay
with `restart: unless-stopped` and authenticated readiness health checks. Base Compose
retains `restart: "no"` for isolated review. The integrated business controller is deployed.
The 0.4 scheduler is inside the backend; automatic enablement is persisted in SQLite.
Keep the live gate false and automation paused pending a separately authorized test.
See AUTOMATION.md, including schema-003 rollback into a new restored directory.

## Authorized private deployment procedure

1. Select a reviewed commit and build an immutable ARM64 image from clean source.
   Dependencies are pinned in `requirements.lock`; install the project with `--no-deps`.
2. Prepare a new private data directory writable by UID/GID 10001. Keep credentials
   outside source/storage. Never reuse legacy application data.
3. Generate an API key with `post-bot-v2 create-api-key --output <private-file>`; values
   are not printed. Store a separate protected copy on the future admin server.
4. Preserve the root-only master Facebook credential unchanged. Provision a separate
   runtime copy owned `root:10001`, mode `0440`, under a protected directory. Mount only
   that file read-only using `compose.facebook.yaml`; do not weaken the master or mount
   the whole host configuration directory. Runtime is non-root, read-only, capability-free.
5. Provide Compose host paths and a verified loopback/tailnet IPv4 binding in protected
   configuration. Mount paths must exist; Compose cannot silently create them.
6. Take/verify an off-device backup before schema upgrades. Startup migrates the database;
   offline `migrate` is also available for maintenance windows.
7. Start only this service after approval. Verify auth, readiness, catalog, file access,
   limits, binding and read-only Facebook identity. No publishing is part of deployment.
8. Integrate the admin application in an isolated review checkout. Production admin
   deployment still requires separate owner approval.

Shutdown drains requests (20-second Uvicorn grace, 25-second container grace). Connections
are scoped to storage operations. Only one worker/replica is supported.

## Backup and restore

```text
post-bot-v2 backup --data-root <store> --output <new-private-path>/snapshot.tar.gz
post-bot-v2 restore --archive <snapshot.tar.gz> --destination <new-directory> --sha256 <trusted-hash>
```

Backup holds a database write reservation while a separate reader makes an online snapshot,
then archives registered immutable media. A manifest contains file sizes/checksums; a
separate archive checksum is written. Missing/corrupt media aborts backup. Credentials
are excluded. Archives can contain private drafts/history: restrict access and encrypt
off-device copies with the owner's approved backup process. The utility compresses and
checksums; it does not encrypt, schedule backups, or transfer them off-device.

Restore requires an absent destination and an explicitly supplied trusted archive hash.
It rejects traversal, links, duplicates, extra paths, oversize, hash mismatches, invalid
schema/foreign keys and corrupt media. It validates in a new private directory and atomically
installs the store. It never overwrites a live store. Limits: 2 GiB uncompressed archive,
256 MiB per file, 30,002 members. Larger stores require a reviewed policy extension.

## Rollback

Stop only Post Bot V2. Preserve the current store and logs. Revert to a compatible reviewed
image without changing data. Unknown schema versions are rejected; there are no automatic
down migrations. For an incompatible rollback, restore the matching backup to a new directory
and point only this service to it after validation. Never overwrite the original store or
alter unrelated containers, SSH, identity, networking, DNS, Tailscale or business applications.

Phase 2 rollback removes the temporary container and private temporary files. The prepared
deployment directory and master credential remain unchanged. Do not globally prune Docker.
