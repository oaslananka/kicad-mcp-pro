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

Renovate (`renovate.json`) is the only dependency update bot. It covers every
ecosystem in the repository: Python (`pyproject.toml`, `uv.lock`), npm/pnpm
(`package.json`, `pnpm-lock.yaml` and package-local `package-lock.json` files),
GitHub Actions, Docker and Docker Compose. Dependabot version updates and
Dependabot security pull requests are not used; Dependabot alerts stay enabled
as an input to Renovate and Dependency Review.

| Update kind | When (Europe/Istanbul) | Pull requests |
| --- | --- | --- |
| Minor, patch, digest and pin | Monday 03:00–07:00, 7 days after release | One grouped PR across all ecosystems |
| Major | 1st of the month 03:00–07:00, 14 days after release | One PR per major update |
| Lockfile refresh | 1st of the month 03:00–07:00 | One PR for all lockfiles |
| Python runtime (Docker images, `.python-version`) | Monday window | Its own PR, so a runtime failure cannot hold other updates |
| Security fix for a Dependabot alert | As soon as a fixed version exists | Its own PR |

Renovate keeps at most three update PRs open and opens at most two per hour. The
dependency dashboard issue lists pending, rate-limited and closed updates. Node.js,
`@types/node` and pnpm major lines are disabled because they are runtime migrations.

Renovate also skips updates that it cannot finish alone:

- GitHub runner images, because KiCad installers and legacy lanes need an exact OS release.
- The development toolchain (Node.js, pnpm, uv and the development Python). Its versions and
  download checksums live in `scripts/dev-toolchain.env` and are copied to workflows and docs.
  Update them together in one maintainer PR. The cloud image's Node.js digest is still updated.

## Merging

Renovate enables GitHub native auto-merge (squash) when it opens a PR. GitHub
merges only after every required status check in the `main-standard` ruleset
(`.github/rulesets/main.json`) passes. `Required PR Gate` fails closed when
any CI job fails, is cancelled or is skipped unexpectedly. The ruleset requires no
approving review and no bot can bypass it, so a failed check keeps the PR open for
remediation. Maintainer and release PRs can use the same path with
`gh pr merge --auto --squash`.

## Compatibility holds

The `fast-uri` override stays below v4, because `ajv` supports only the v3 range.

Python **3.15 and later** is excluded by the `Python runtime` rule in
`renovate.json`, following the incompatible
[#1495](https://github.com/oaslananka/kicad-mcp-pro/pull/1495) upgrade. The four
release Docker stages currently require Python 3.14, and the locked `grpcio`
dependency could not build the 3.15 Alpine image without a compiler. The rule keeps
Python 3.14 patch updates and other Docker updates; remove it in the reviewed
migration PR once base images, locked wheels on both platforms, policy/regression
tests and protected container CI are ready.

The ChatGPT Apps SDK's Hono override is restricted to `>=4.13.16 <5` by a
package-specific Renovate rule. MCP TypeScript SDK 1.32.2 declares
`hono: ^4.11.4`; the automatically merged Hono 5 upgrade (#2136) exceeded that
range even though the app smoke checks passed. Retain the latest compatible
patched v4 release; remove the hold when the SDK's declared range and targeted
integration tests support v5.

## Lockfile maintenance

Renovate updates each manifest and its lockfile together. The tracked lockfiles
remain authoritative build inputs:

- Python: `pyproject.toml` + `uv.lock`;
- pnpm/npm: `package.json` + `pnpm-lock.yaml` or the package-local `package-lock.json`.

The monthly lockfile-maintenance PR refreshes transitive resolution with the same
CI. CI uses frozen/locked installs and therefore rejects stale or unexpectedly
regenerated lockfiles.

## Vulnerability monitoring

Dependabot alerts feed Renovate, which opens a security PR outside the weekly window
and without the release-age wait as soon as a fixed version exists. Dependency audit
scripts, CodeQL, Gitleaks, Trivy, and Scorecard provide additional detection and
policy evidence. Security-sensitive updates should be prioritized according to
[`SECURITY.md`](https://github.com/oaslananka/kicad-mcp-pro/blob/main/SECURITY.md).

## Vendoring and generated code

Vendored code and generated artifacts should be avoided unless there is a clear release or interoperability reason. If unavoidable, document:

- upstream source and version;
- license;
- update procedure;
- verification command;
- reason the dependency cannot be consumed through normal package management.

## Release dependency evidence

Release workflows should produce SBOMs, checksums, and provenance evidence when supported by the artifact class. See [`../security/release-security.md`](../security/release-security.md) and [`../security/release-integrity.md`](../security/release-integrity.md).
