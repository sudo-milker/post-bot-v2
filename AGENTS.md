# Project instructions

Build Post Bot V2 exclusively for Blake's PC Repair. This is an independent backend
project; do not copy legacy Post Bot code, databases, schemas, or multi-business architecture.

The existing business admin dashboard is the operational interface. Do not build a
standalone operational dashboard. Integrate through a secure server-to-server API;
browser clients must never receive backend service credentials or social platform tokens.

Facebook is the first destination. Each post has one internal title, one body and one
optional attached image, with an enabled/disabled rotation setting. The same image bytes may be uploaded
for multiple posts; preserve independent image ownership and replacement for each post. Preserve revisions and immutable media.
The owner removed editorial approvals, variation controls, categories, tags, import/export
and post previews. Do not reintroduce them into the operational controller. Existing stored
caption variations may be rotated without adding composition controls.

Image-free posts are eligible and publish as text. Fail closed when an attached image is
invalid or missing from storage, or account identity or credentials are missing.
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

The owner authorized implementation, mocked validation and production deployment of the
persistent automatic publishing engine and its Marketing controls. Keep automation paused
and the live-publication runtime gate false until a separately authorized controlled test.
Do not make real publication requests during implementation or deployment verification.
Preserve production content, credentials and the existing private admin access boundary.
When implementation begins, run checks appropriate to the actual changes and document
what was verified and any remaining limitations.
