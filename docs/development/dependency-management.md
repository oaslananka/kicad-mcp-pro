# Dependency Management

KiCad MCP Pro uses reviewable dependency declarations, lockfiles, audit jobs, and pinned release infrastructure to reduce supply-chain risk.

## Dependency sources

| Ecosystem | Primary files | Policy |
| --- | --- | --- |
| Python | `pyproject.toml`, `uv.lock` | Use `uv` lockfiles and review dependency updates through pull requests. |
| Node / npm / pnpm | `package.json`, `pnpm-lock.yaml`, package-level lockfiles | Use lockfiles and Corepack-managed package managers. |
| Docker | `Dockerfile` | Pin base images by digest and avoid unpinned package-manager bootstrap steps. |
| GitHub Actions | `.github/workflows/*.yml` | Pin third-party Actions to full commit SHAs and keep job permissions minimal. |

## Automated update ownership

Dependabot owns version updates for the repository except the
`integrations/chatgpt-app/apps-sdk` npm project, where Renovate owns normal
version updates. Dependabot remains the security-update producer for that path
and the rest of the repository. Mergify is the single merge authority.

Routine version-update checks stay weekly but are staggered across the
Europe/Istanbul maintenance window so independent updater jobs do not create a burst of
pull requests and full CI runs at the same time:

| Updater | Scope | Weekly window |
| --- | --- | --- |
| uv | `/` | Monday 04:00 |
| npm/pnpm | `/` | Monday 12:00 |
| Renovate npm (Dependabot security only) | `/integrations/chatgpt-app/apps-sdk` | Monday 03:00–07:00 |
| npm/pnpm | `/packages/kicad-fixtures` | Tuesday 12:00 |
| npm | `/packages/mcp-npm` | Wednesday 04:00 |
| GitHub Actions | `/` | Thursday 04:00 |
| Docker | `/` | Friday 04:00 |
| Docker Compose | `/` | Friday 12:00 |

Dependabot limits each version-update backlog to two open pull requests (zero for the Renovate-owned path); Renovate limits its backlog to one. Both apply a
five-day cooldown before newly released versions are eligible. GitHub's cooldown and
open-pull-request limit apply to version updates, not Dependabot security updates, so
vulnerability remediation is not delayed by this backpressure policy.

Routine version updates are grouped per ecosystem and package-manager boundary to
reduce PR and CI churn. Major updates remain in separate groups for clear review and
failure isolation, but are eligible for automatic merging after the same protected CI.
Security groups remain separate to limit PR fan-out. The package-manager boundaries
and update ownership above prevent duplicate update PRs.

Dependabot pull requests are ordinary protected pull requests: required CI and the
`main` ruleset still apply, and no dependency bot is allowed to bypass those gates.
Mergify provides a serial, one-PR-at-a-time protected queue for all genuine Dependabot
and Renovate PRs. It explicitly mirrors all required status-check contexts from
`.github/rulesets/main.json`, requires zero unresolved review threads and literal
success for every named check. Queue and merge conditions are identical; squash
merging, branch protection injection and no automatic failed-check retries remain
unchanged. No label, manual command, branch group or update-type exception is needed.
Human-authored and release PRs remain command-only. Failed checks, conflicts and
unresolved review threads must be fixed; no bypass is permitted.

Docker **Python 3.15 and later** version updates are temporarily excluded by a
single image-specific `ignore` rule in `.github/dependabot.yml`, following the
incompatible [#1495](https://github.com/oaslananka/kicad-mcp-pro/pull/1495)
upgrade. The four release Docker stages currently require Python 3.14.9, and
the locked `grpcio` dependency could not build the 3.15 Alpine image without
a compiler. Dependabot classifies `3.14 -> 3.15` as SemVer **minor**, so a
`semver-major` exclusion would not work. The `>= 3.15.0` rule preserves
Python 3.14 patch suggestions and other Docker dependencies. It also defers
Python 3.15+ automated security version updates, so retain vulnerability
monitoring and reassess this deliberate compatibility hold when the base
images, locked wheels on both platforms, policy/regression tests and protected
container CI are ready. Remove the ignore in the reviewed migration PR.

The ChatGPT Apps SDK's Hono override is temporarily restricted to `>=4.13.16 <5`
by a package-specific Renovate rule. MCP TypeScript SDK 1.32.2 declares
`hono: ^4.11.4`; the automatically merged Hono 5 upgrade (#2136) exceeded that
range even though the app smoke checks passed. Retain the latest compatible
patched v4 release and existing security monitoring; remove the hold when the
SDK's declared range and targeted integration tests support v5. This does not
change other automatic merge rules or Dependabot security coverage.

## Lockfile maintenance

When a supported dependency update changes resolution, Dependabot updates the matching
manifest and lockfile together where the ecosystem supports it. The tracked lockfiles
remain authoritative build inputs:

- Python: `pyproject.toml` + `uv.lock`;
- pnpm/npm: `package.json` + `pnpm-lock.yaml` or the package-local `package-lock.json`;

Lockfile-only refreshes that are not caused by an available dependency version are a
maintainer task and must use the repository's pinned toolchain. CI uses frozen/locked
installs and therefore rejects stale or unexpectedly regenerated lockfiles.

## Update process

1. Dependabot or Renovate opens an update PR in its owned scope.
2. Required CI, dependency review, security checks and relevant package builds run.
3. Mergify automatically queues the bot PR after all protected checks succeed and review threads are resolved.
4. Mergify merges serially under the current main ruleset; failed checks or conflicts remain blocked for remediation.
5. Human-authored and release PRs retain the maintainer command workflow.

## Vulnerability monitoring

Dependabot alerts and Dependabot security updates own automated vulnerable-dependency
remediation. Dependency audit scripts, CodeQL, Gitleaks, Trivy, and Scorecard provide
additional detection and policy evidence. Security-sensitive updates should be
prioritized according to [`SECURITY.md`](https://github.com/oaslananka/kicad-mcp-pro/blob/main/SECURITY.md).

## Vendoring and generated code

Vendored code and generated artifacts should be avoided unless there is a clear release or interoperability reason. If unavoidable, document:

- upstream source and version;
- license;
- update procedure;
- verification command;
- reason the dependency cannot be consumed through normal package management.

## Release dependency evidence

Release workflows should produce SBOMs, checksums, and provenance evidence when supported by the artifact class. See [`../security/release-security.md`](../security/release-security.md) and [`../security/release-integrity.md`](../security/release-integrity.md).
