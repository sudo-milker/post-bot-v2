# Operations boundary

Initialization creates a source repository and prepares a separate server directory.
It does not install a running service, open a listener, schedule jobs, or enable publishing.

Keep production credentials and deployment-specific configuration outside the source
tree and outside Git. Store future runtime data and media on explicitly owned persistent
storage. Do not copy the retired application's database into this project.

Before the first deployment, define service ownership, network restrictions, logging
redaction, readiness checks, encrypted off-device backups, restore verification, and
rollback procedures. Runtime health must distinguish process availability from publishing
readiness and credential validity.

Use an immutable source revision for deployment. Record the exact running revision.
Never rebuild from an unreviewed or stale source directory. Scope changes to this service;
preserve host identity, SSH, networking, remote access, Docker, unrelated applications,
and the existing business website and administration infrastructure.

Do not enable a service merely because a valid Facebook credential exists. Controlled
live testing and automatic publishing are separate owner-authorized release stages.
