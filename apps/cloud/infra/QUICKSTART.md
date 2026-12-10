# Quick start: a new Cloud host from Doppler

This is the short path through the [portable runbook](PORTABLE-DEPLOY.md). It
keeps the same model: **Doppler is the source of configuration and secrets**,
the host builds the reviewed `main` itself, and the only public entry point is a
dedicated Cloudflare Tunnel. The helpers below only prepare Doppler and
Cloudflare; they never deploy code. Both are a dry run unless you add `--apply`.

## What you need

| Item | Notes |
| --- | --- |
| Linux host with systemd | A VPS, a mini PC, or Windows with WSL2 (Ubuntu, systemd enabled). macOS is not supported by the installer; use a small Linux VM or VPS. |
| Docker Engine + Compose, Git, Node 24, Doppler CLI | Install from the official sources. |
| A domain on Cloudflare | One hostname for this Cloud, for example `cloud.example.com`. |
| A GitHub OAuth app | Callback URL is printed by step 1. |
| Your own `doppler login` | Write access to the Cloud config. The host itself later gets a separate **read-only** token. |
| A Cloudflare API token | Account → Cloudflare Tunnel → Edit; Zone → DNS → Edit; Zone → Zone → Read. |

`bash scripts/deploy-host.sh preflight` reports which of these a host still lacks.

## 1. Fill Doppler (on the target host)

```bash
cd apps/cloud
node scripts/init-doppler-config.mjs \
  --origin https://cloud.example.com --project kicad-mcp-pro --config prd_cloud
```

This detects the host name and machine id, picks an unused private `/29` for the
dedicated ingress network, derives the OAuth URLs from the origin, generates a
database password and the auth root secret, and keeps every device/connector
flag `false`. It prints what it would write (secrets redacted). **Values that
already exist in Doppler are never changed**, so it is safe to re-run. Review
the plan, then add `--apply`.

Then create the GitHub OAuth app with the printed callback URL and store
`GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET` in Doppler.

## 2. Create the tunnel and DNS route

```bash
export CLOUDFLARE_API_TOKEN=...   # in your shell only
doppler run -p kicad-mcp-pro -c prd_cloud -- \
  node scripts/provision-cloudflare-tunnel.mjs \
  --account-id <ACCOUNT_ID> --zone-id <ZONE_ID> \
  --doppler-project kicad-mcp-pro --doppler-config prd_cloud
```

The dry run only reads Cloudflare and shows the plan. With `--apply` it creates
(or reuses) one remotely managed tunnel, routes the hostname to
`http://<KICAD_TUNNEL_APP_IP>:8787` with a 404 for every other host, creates
the proxied CNAME, and stores `KICAD_CLOUDFLARE_TUNNEL_TOKEN` in Doppler. It
refuses to touch a DNS record that already points elsewhere and refuses a
locally managed tunnel. Use a separate tunnel per host.

## 3. Give the host its own read-only token and install

```bash
bash scripts/setup-vps-doppler.sh kicad-mcp-pro prd_cloud   # prompts for the token
export KICAD_DOPPLER_SCOPED=true
bash scripts/deploy-host.sh preflight
KICAD_CLOUD_EMPTY_DB_CONFIRMED=empty-database-authorized bash scripts/deploy-host.sh install
```

Run these from `apps/cloud` in a clean, dedicated checkout of reviewed `main`.
First installation creates an empty database; never confirm that for a move
that still needs existing user data.

## 4. Later releases

`pnpm deploy` (repository root) performs the CI-gated, rollback-protected application update. The
optional release timer is installed separately (see the portable runbook).

**Routine updates do not run database migrations.** When a release adds a
migration (for example `025_usage_monthly`), take a backup and apply it once:

```bash
bash scripts/doppler-runtime.sh bash scripts/production-backup.sh
bash scripts/doppler-runtime.sh docker compose -f infra/compose.production.yml \
  run --rm app node dist/migrations-cli.js --status
bash scripts/doppler-runtime.sh docker compose -f infra/compose.production.yml \
  run --rm app node dist/migrations-cli.js --apply
```

Until it is applied, tool calls are still recorded in the call log; the
migration then rolls them up into the monthly counters.

## What is still manual, on purpose

- OAuth provider registration, the Cloudflare account and the first live
  sign-in are owner actions.
- The deployment host pulls reviewed `main`; GitHub never gets SSH or a deploy
  token. There is no prebuilt public image for Cloud yet: publishing one is a
  release-integrity decision (signing, provenance and a protected environment)
  and is tracked separately from these helpers.
- These helpers were verified with offline tests only. Run the dry runs first,
  and accept a real disposable host end to end before relying on them.
