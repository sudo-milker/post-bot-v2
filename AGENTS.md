# Project instructions

Build Post Bot V2 exclusively for Blake's PC Repair. This is an independent backend
project; do not copy legacy Post Bot code, databases, schemas, or multi-business architecture.

The existing business admin dashboard is the operational interface. Do not build a
standalone operational dashboard. Integrate through a secure server-to-server API;
browser clients must never receive backend service credentials or social platform tokens.

Facebook is the first destination. Design every individual marketing post around its
own dedicated image. Keep content approval, caption/image revisions, scheduling,
rotation, publishing, and immutable history explicit and independently testable.

Fail closed when a required image, approval, account identity, or credential is missing.
Never automatically retry an ambiguous publication. Reconcile its outcome before another
attempt that could duplicate the post. Preview, manual publication, and scheduling must
use the same content and media preparation path.

Publishing must be disabled by default. A future controlled live test and automatic
publishing activation require the owner's explicit authorization. Never publish as part
of setup, tests, deployment verification, or a dry run.

This repository is public. Never commit credentials, production environment files,
private infrastructure details, retirement backups, business records, media libraries,
runtime databases, or logs. Keep examples empty or obviously synthetic. Review the
complete staged diff and tracked file list before every push.

Preserve unrelated services, operating-system configuration, SSH access, networking,
remote access infrastructure, and the existing business website/admin application.
Use narrowly scoped deployment operations; never use indiscriminate Docker pruning.

Phase 3 authorizes private persistent backend deployment and a local-review Marketing
controller in the existing business admin application. Keep production content empty.
Do not deploy business admin changes, add publishing or active scheduling without
separate authorization. Preserve the root-only master Facebook credential.
When implementation begins, run checks appropriate to the actual changes and document
what was verified and any remaining limitations.
