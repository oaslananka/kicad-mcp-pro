# KiCad MCP Pro — Doppler, GitHub CI and portable Cloud

Cloud uses a dedicated host-local runtime config; GitHub CI quality and publishing secrets remain separate consumers.

## Single source of truth

Authoritative Doppler project **kicad-mcp-pro**; config **main** holds CI and publication settings. Owner updates quality and publishing values there; Cloud host runtime uses its dedicated config.

No extra Doppler configs named ci, deploy, release or gui-signing are needed.
Existing Cloud runtime `prd_cloud` and other configs must not be deleted or repointed without consumer acceptance.

**Security limit:** Doppler service tokens are config-scoped, not key-scoped.
A main token provides access to ALL production credentials, so it must NEVER
be available in ordinary pull-request CI. Doppler's native GitHub sync copies
every secret in its configured source, which would be unsafe for a combined
main config. Do not connect that bulk sync to this repo. Cross-config
Doppler references also may require a paid plan; none are required here.

Official docs:
- https://docs.doppler.com/docs/service-tokens
- https://docs.doppler.com/docs/github-actions
- https://docs.doppler.com/docs/secrets

| Consumer | Implementation |
| --- | --- |
| SonarCloud/Codacy CI | Existing individually scoped GitHub Actions secrets; source values mirrored from Doppler main by trusted, allowlisted operator sync |
| Live model checks | Existing GitHub provider secrets/environment; mirrored from Doppler main |
| Release automation | Existing protected Python/npm workflow secret interfaces; no Tauri GUI signing |
| Production deployment | Host-local read-only token scoped to Cloud runtime config; no production credential in hosted preflight |

Selected GitHub secret **copies** will still physically exist, even though
all edits originate in Doppler main. A single repo-wide main service token
would reduce the number of copies at the cost of exposing database, signing
and Cloud credentials to PR jobs; this design intentionally avoids that.

## Synchronize selected GitHub secret copies

On a trusted authenticated machine (not GitHub Actions), with Doppler CLI
already logged in and GitHub CLI authenticated as repository owner
oaslananka, run dry-run first (fetches no secret values and writes nothing):

~~~bash
bash scripts/sync_doppler_github.sh quality
~~~

After main has all required nonempty values, copy the selected groups.
Only run groups with verified values:

~~~bash
bash scripts/sync_doppler_github.sh quality --apply
bash scripts/sync_doppler_github.sh live-eval --apply
bash scripts/sync_doppler_github.sh release --apply
bash scripts/sync_doppler_github.sh gui --apply
~~~

The Bash helper runs on a trusted machine (Git Bash works on Windows). It checks
the exact GitHub identity and repo; denies GitHub Actions runners, refuses
arbitrary names or alternative Doppler configs, preflights the selected group
**before any writes**, and pipes each value to GitHub's encrypted secret setter. It prints only the names
and targets, never values. A failed GitHub write may leave a partial sync:
inspect target metadata and retry safely.

The explicitly permitted targets live in the code. Repo-level quality keys
are SONAR_TOKEN, CODACY_PROJECT_TOKEN, CODECOV_TOKEN and SEMGREP_APP_TOKEN.
The optional \`quality-extra\` group mirrors CODECOV_TOKEN and SEMGREP_APP_TOKEN only when populated.\nLive model NVIDIA_API_KEY and OPENCODE_ZEN_API_KEY go to the existing GitHub
environment live-model-evals; OPENAI_KEY currently uses repo-level lookup.
Release GitHub App and GUI signing values use their existing repo-level
workflow secret contracts until a separately reviewed environment migration.

Missing GitHub secret **values cannot be fetched back** through GitHub API.
Import missing originals into Doppler main privately using the provider or
an already authorized source. Never paste keys in chats, Git, PRs, files,
CI logs or Context Ledger. Do not delete existing GitHub secrets until
required checks, live evaluations and protected release workflows pass.

An optional hourly trusted VPS sync can be activated **later**, only after
the manual scoped sync and provider acceptance. No timer, cron job or
background secret-sync service has been installed by this PR. Until then,
the sync is deliberately an explicit command, not instantaneous mirroring.

## Host-selected Cloud deploy

Cloud runtime credentials belong in the dedicated `prd_cloud` config, not
in ordinary CI. The obsolete remote hosting API has been retired. The local
host uses the official Doppler CLI with a directory-scoped read-only service
token and the target hostname/machine digest in Doppler. `pnpm deploy:check`
and `pnpm deploy` run on that selected device. GitHub's manual Cloud preflight
verifies source eligibility only and does not receive runtime credentials.
See [portable deployment](https://github.com/oaslananka/kicad-mcp-pro/blob/main/apps/cloud/infra/PORTABLE-DEPLOY.md) for host
setup, unchanged-domain moves, database recovery and first installation.
Keep existing quality, release and other secret consumers unchanged.
