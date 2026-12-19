# Hosted Cloud read-only acceptance gate (ordered runbook)

**Status: not executed.** This is the ordered gate for opening the hosted
Cloud to Claude and ChatGPT as a **read-only** remote MCP connector. It
sequences the open items in
[platform compatibility](platform-compatibility-2026-11-04.md) and the draft
[reviewer cases](cloud-review-cases-2026-11-04.md); it does not replace them.
Recheck the published Claude and OpenAI directory requirements on the day of
submission. Nothing here has been submitted.

Native writes and the generic `local_mcp_write` / `local_mcp_call` bridge are
**out of scope** for the first listing. Keep them off in the deployment used
for review.

## Observed state (2026-12-19, anonymous read-only probes)

| Probe | Result |
| --- | --- |
| `GET /health` | `status ok`, `remoteConnector not_implemented`, `nativeWriteReady false`, revision `09995032` (2026-12-10) |
| `GET /.well-known/oauth-protected-resource` | `scopes_supported: ["projects:read"]` |
| anonymous `POST /mcp` | `401` |

`remoteConnector: not_implemented` means the managed-read flag
(`CONNECTOR_MANAGED_READ_ENABLED`) and the other read pilots are off in that
deployment, so the connector exposes no project read tools yet. The deployed
revision is behind `main`; the Cloud changes since then include the offline
device edge/ingress acceptance, reviewed-environment attestation, host
isolation and deploy/rollback health verification.

Local evidence for `main` at the time of writing: Cloud typecheck and build
clean; `npm test` 484 passed, 0 failed, 76 skipped. The skipped tests need
`TEST_DATABASE_URL` (PostgreSQL) or a non-Windows host and are exercised by
the `Cloud CI` workflow (Postgres 17), which was green on `main` on
2026-12-18. A local pass is not evidence for those database-backed
authorization and isolation tests.

## Ordered gate

Do not skip ahead. Each step produces a dated evidence note.

1. **Deploy current `main`.** Use the documented local deployer
   (`apps/cloud/infra/PRODUCTION-DEPLOY.md`); it checks exact main CI and
   Cloud CI, verifies the public `/health` revision and rolls back on failed
   acceptance. Confirm `/health` reports the new revision.
2. **Enable only the managed read path** for the review deployment
   (`CONNECTOR_MANAGED_READ_ENABLED`). Leave the native-write flags unset.
   Confirm `/health` shows a read mode and `nativeWriteReady: false`, and that
   `scopes_supported` is still only `projects:read`.
3. **Use a disposable public fixture project.** Pair a dedicated device and
   grant that one project. No private board, secret or local path.
4. **Real OAuth code + PKCE login** in ChatGPT and in Claude, through the
   `/api/auth` issuer. Record client identity type only, never credentials.
5. **Token lifecycle:** refresh, expiry, client revocation, and withdrawal of
   the project grant (grant Off) must each stop access immediately.
6. **Isolation:** a second client and a second account must not see the
   fixture project (same-user/different-client and cross-account).
7. **Reviewer cases:** run the 5 positive and 3 negative cases in
   [cloud-review-cases-2026-11-04.md](cloud-review-cases-2026-11-04.md) with
   real clients. Replace case 5 if `get_project_board_counts` is not reported
   available. Record tool names, observed output summary and screenshots.
8. **Annotations:** every tool in `tools/list` for the review deployment must
   declare `readOnlyHint: true`. Confirm no write or generic-bridge tool is
   listed for a read-only grant.
9. **Domain and publisher verification**, then a safe demo recording. Put any
   reviewer credentials only in the platform's secure review fields.
10. **Browser smoke** of the Cloud UI on the new deployment.
11. Only then upload to the Claude directory and the OpenAI plugin review.

## Stop conditions

Stop and fix, rather than work around, if any of these occur: a tool without
`readOnlyHint: true` in a read-only grant, any cross-client or cross-account
read, access that survives revocation, a local path in a result, or a
`projects:write` scope advertised by the review deployment.

## Before any write enablement (separate, later)

Edit access needs its own host-specific live acceptance on a disposable
project (ChatGPT, Claude, and any other listed client), an updated local
Connector, and a dated evidence record. Do not enable it on the listed
deployment on the basis of earlier notes.
