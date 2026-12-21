# Maintenance Policy

## Local Gates

Use these commands before pushing:

```bash
task install
task pre-push
task ci
```

`task pre-push` runs only checks selected by the files being pushed: scoped Ruff
and mypy, matching unit tests, architecture/tool-contract checks, and conditional
workflow, web, Cargo, metadata, or compatibility validation. `task ci` remains the
full local parity command and includes the repository-wide suite with the 83%
coverage threshold, security checks, docs/package builds, and release validation.

`task security:local` is stricter about workstation tools. It requires
Gitleaks, actionlint, and zizmor, and runs OSV Scanner and Trivy when installed.
Missing required binaries fail with install guidance instead of silently
skipping the scan.

## Dependency Updates

Renovate is the single automated source for dependency version and security update
PRs, using `renovate.json`. Dependabot version and security update PRs are not used,
which prevents duplicate bot ownership; Dependabot alerts stay enabled as Renovate's
security input.

All dependency PRs remain subject to the protected `main` ruleset and required CI.
Renovate turns on GitHub native auto-merge, and GitHub merges only after every
required check passes on an up-to-date branch. Major updates arrive monthly after a
14-day release age; Node.js and pnpm major lines and Python 3.15+ stay deliberate
migrations.

## Security Scans

Required gates are Ruff, mypy, pytest with coverage, Bandit, the pip-audit backed
dependency audit, Gitleaks in CI, actionlint, and zizmor workflow checks. The
dependency audit may only acknowledge exact package, version, and advisory
combinations that have an upstream no-fix or metadata mismatch, and each
acknowledgement must be recorded in `scripts/audit_dependencies.py` with
authoritative source URLs.

The Tauri lockfile is additionally checked with pinned `cargo-audit` in the required CI security gate when Rust audit inputs change.
Known RustSec findings are tracked in `.github/security/rustsec-baseline.json` by
exact advisory, package, version, and category with a rationale and revisit trigger;
new findings and stale baseline entries fail closed rather than being globally ignored.

OSV Scanner, Trivy filesystem scans, Scorecard, CodeQL, Hadolint, and
authenticated external supply-chain scans are recommended scheduled or
release-time checks.

## Release Ownership

`release-please` is the changelog and release PR source of truth. Registry
publishing is restricted to protected release workflows after tests, security
checks, build, SBOM, checksums, and artifact attestation complete.
