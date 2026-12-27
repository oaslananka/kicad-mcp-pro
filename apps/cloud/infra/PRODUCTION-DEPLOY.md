# Production deployment: Doppler-selected Linux host

Use the [portable deployment runbook](PORTABLE-DEPLOY.md) for initial installation
on a Linux workstation or VPS. The canonical source is protected `main` of
`oaslananka/kicad-mcp-pro`; runtime config is the dedicated Cloud Doppler config.
Match `KICAD_DEPLOY_TARGET_HOST` and `KICAD_DEPLOY_TARGET_ID` to the selected
device and use a unique dedicated `KICAD_TUNNEL_NETWORK`. The same HTTPS origin
can be retained when relocating. No application or database ports are published.
A dedicated remotely managed Cloudflare Tunnel is the public entry point;
unrelated services remain on their own networks. The ingress route is
`http://<KICAD_TUNNEL_APP_IP>:8787` on the dedicated network, with the existing
public Host header and 404 fallback.

## Routine application-only updates

From the clean dedicated checkout, after scoped Doppler enrollment:

```bash
pnpm deploy:check
pnpm deploy
```

The local deployer checks exact successful main CI and Cloud CI, allowing
path-filtered Cloud CI reuse only when GitHub's complete comparison confirms
no Cloud inputs changed. It refuses a stale checkout/source, wrong device,
changed ingress or Doppler configuration drift during the build. It retains one
previous app image, replaces only the app, and verifies the exact public
`/health` revision plus OAuth/UI/MCP smoke. It rolls the app image back on
failed acceptance. Database volumes and schema are not recreated or migrated
by routine updates. The GitHub manual preflight is read-only and contains no
production deployment token or remote shell access.

The optional systemd user timer uses the same local script. Install it only
after verified old-watcher shutdown and destination confirmation, as specified
in the portable runbook. Use `systemctl --user disable --now
kicad-cloud-production.timer` to pause it before a move. If the previous VPS
is unreachable, do not assume its watcher was stopped; resolve the cutover
independently before enabling another automatic watcher.

## Remote editing (owner only)

Remote editing is OFF by default and stays off until every step below is done.
Enabling it also opens the signed device endpoints described in
[Device ingress is a separate acceptance gate](PORTABLE-DEPLOY.md#device-ingress-is-a-separate-acceptance-gate).
Decide that first: it is an owner security decision, not a routine update.

Cloud sends each remote edit to the owner's Connector with a single-use ticket
over the device-authenticated session. The ticket binds device, project,
session, exact arguments and a deadline of a few seconds. No signing key is
configured on the server or on the computer.

1. **Connector release.** Release the Connector that accepts these tickets
   together with this deployment. Connector 4.37.1 and earlier expect a signed
   request and refuse every remote edit from this server.

2. **Doppler values.** `CONNECTOR_WS_ENABLED`, `PAIRING_DEVICE_API_ENABLED`,
   `CONNECTOR_MANAGED_READ_ENABLED` and `CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED`
   set to `true`; `OWNER_ALLOWED_EMAILS` listing only the owner. Editing applies
   to every account that can sign in, so deployment is refused while that list
   is empty.

   To let everyone sign in, also set `OPEN_SIGN_UP=true` and keep the owner in
   `OWNER_ALLOWED_EMAILS`. Each person can then edit only projects on computers
   they paired themselves and allowed for editing. Set it back to `false` and
   deploy to close sign-in again; accounts that are not listed can then no longer
   start a session.

3. **Deploy.** A Doppler change alone does not redeploy: the watcher exits when
   the running revision already matches `main`. Set the values before the merge
   that should carry them.

4. **Verify.** `/health` reports `"nativeWriteReady":true`. Then reconnect each
   AI app so that it asks for editing, pair the computer, and choose **Edit** on
   the project.

**First deployment without the issuer key.** The watcher rolls back by starting
the previous image with the new Compose file. An image that still expects the
issuer key cannot start that way while editing is on. Set
`CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED=false` for that one deployment, verify
it, then turn editing on with the next revision. The old
`OFFLINE_WRITE_ISSUER_PUBKEY_SHA256` value and the `kicad-cloud-write-issuer`
volume are unused afterwards; keep them until no rollback to an older image is
needed.

To turn editing off, set `CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED=false` and
deploy a new revision. Turn the named tools off with it; they need this setting.

**Named tools.** `CLOUD_MCP_DIRECT_TOOL_PILOT=true` publishes each reviewed
KiCad tool under its own name and removes the generic `local_mcp_*` gateway, so
local tools outside the reviewed set are no longer reachable through Cloud. It
needs managed reads and writes on. AI apps read the tool list when they connect;
reconnect them after the change.

**Preview tools.** `CLOUD_MCP_PREVIEW_TOOLS=true` adds newer named tools, such as
placement and routing, that are not in the published list yet. Use it on staging
only and leave it off in production: directory reviewers compare the live list
with the submitted one.

**Extra tools.** `CLOUD_MCP_EXTRA_TOOLS=true` adds named tools for file output, part
search, analysis, design rules and more. The same rule applies: staging only. Each one
is offered by name, because the ChatGPT directory does not accept a tool that runs
other tools.

## Recovery

Before moving the public origin, establish whether old PostgreSQL data is
available. Restore a verified encrypted archive on an isolated target and
review migration checksums and authorization fences. If no archive exists,
only explicit owner authorization permits a fresh empty production database;
it cannot recover accounts, sessions, OAuth grants, device or project records.
Keep local device keys and project files intact. Start with all device/connector
pilot flags disabled and reaccept the pinned trusted ingress and real device
workflow before enabling them. Verify actual OAuth sign-in separately.
A new app image is not a database backup. Never prune unrelated Docker resources.

## Production-only operational checks and database recovery

The following checks create neither staging nor a second application image.

After a release, execute:
    node scripts/production-smoke.mjs

The script verifies HTTPS, the premium page and CSS, honest connector status,
OAuth resource metadata, anonymous MCP denial and disabled signup.

For a private single encrypted database snapshot, execute on the VPS:
    doppler run -p kicad-mcp-pro -c prd_cloud -- bash scripts/production-backup.sh

The backup and restore scripts resolve the single healthy database by Docker Compose project and service labels (`kicad-cloud`, `db`), verify database identity and refuse ambiguous, unhealthy or unrelated resources.

Production Doppler must contain KICAD_BACKUP_AGE_IDENTITY and its corresponding
KICAD_BACKUP_AGE_RECIPIENT. The script streams a logical pg_dump through
authenticated age encryption, verifies decryption and pg_restore archive
parsing, and atomically replaces one private encrypted snapshot in the
Ubuntu account's home directory. It does not create Docker images or leave
plaintext PostgreSQL backups.

Limits: this same-host snapshot is NOT offsite disaster recovery and archive
parsing is NOT a full restore test. VPS disk loss could destroy both the live
database and this snapshot. No automated backup cadence or remote retention
policy is configured yet. A remote destination and restore acceptance are
needed before storing real customer data.

The existing backup and full local restore can be complemented by the
separate-machine verification documented in
[Production database recovery acceptance](../docs/PRODUCTION-DATABASE-RECOVERY-ACCEPTANCE.md).
Only encrypted archives cross machine boundaries; the independent host uses
its own Doppler identity and an isolated RAM-only PostgreSQL restore.

## Full encrypted restore validation

Cloud now includes scripts/production-restore-drill.sh. It restores the
production age-encrypted backup into a disposable, isolated, tmpfs-only
PostgreSQL 17 container and checks checksum ledger, security triggers
and core metadata against the live DB. It does not modify production.
See docs/PRODUCTION-DATABASE-RECOVERY-ACCEPTANCE.md.

The offsite replication command additionally requires an explicitly
configured owner-controlled SSH destination and separate-machine restore
with its own secret-manager identity. An encrypted local backup and
same-VPS full restore are not substitutes. Do not introduce unapproved
storage spend or run live schema changes before independent recovery.

This is NOT offsite disaster recovery. Production migrations 020 and 021
and the managed native DRC rollout remain on hold until the encrypted
archive is restored and verified on a separate owner-controlled host.
The successful same-VPS 019-to-021 rehearsal is not offsite recovery.


## Current production-snapshot migration rehearsal

The optional `--rehearse-schema` mode of
`scripts/production-restore-drill.sh` uses the **same checksum-aware
migration runner** as production, against an isolated, RAM-backed copy
of the encrypted production snapshot. It detects the live schema
version and the reviewed migration manifest's latest version; it
does **not** hardcode the October 2026 schema 006 to 012 transition.
The test must run from a checkout with built `dist` and the SQL files;
the operator must point `KICAD_CLOUD_RESTORE_TEST_IMAGE` to an
already-reviewed local Cloud runtime image, which supplies Node.js
dependencies. This does not update the live database or deploy an image.

The acceptance checks require historical checksums to match, all
pending migrations to apply once and reapply idempotently, security
and project metadata counts to remain unchanged, and newly introduced
native operation permissions to be empty. A passing **same-host**
rehearsal is not offsite disaster recovery; independent encrypted
cross-machine restore remains a separate gate.

Earlier 27 October 2026 evidence demonstrated a 006-to-012 schema
rehearsal. That historical test cannot stand in for today's
production-snapshot migration acceptance.
