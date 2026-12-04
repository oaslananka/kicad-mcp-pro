# Contributing to KiCad MCP Pro

Thank you for improving KiCad MCP Pro. Keep changes focused, include tests for
behavioral changes, and use Conventional Commit messages.

## Community standards

By participating, contributors agree to follow [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).

Contribution mechanics are documented in [`docs/development/commit-conventions.md`](docs/development/commit-conventions.md), [`docs/development/testing-policy.md`](docs/development/testing-policy.md), and [`docs/development/release-process.md`](docs/development/release-process.md). Security-sensitive findings must be reported privately through [`SECURITY.md`](SECURITY.md), not through public issues or pull requests.

## Contribution licensing

Contributions are accepted under [GNU AGPL v3.0](LICENSE) through normal GitHub
pull requests. No contributor license agreement (CLA), DCO signature, `git commit -s`,
or copyright transfer is required. Contributors must have the right to submit
their work under the project license and identify third-party material.

## Coding standards

Follow [`docs/development/coding-standards.md`](docs/development/coding-standards.md). In brief: keep changes focused, typed, testable, and honest about heuristic behavior; do not bypass the KiCad adapter seam; avoid direct use of untrusted paths or shell interpolation; and update generated docs when tool contracts change.

## Development Setup

Requirements:

- Node.js 26.13.1 (default) or Node.js 24.22.3 (supported LTS fallback); Node 25 is not supported
- pnpm 11.28.6 (install explicitly; Node 26 does not bundle Corepack)
- Python 3.13 and uv

Install the development dependencies:

```bash
npm install --global pnpm@11.28.6 --no-audit --no-fund
pnpm install --frozen-lockfile
uv sync --all-extras --frozen
```

Copy `.env.example` to `.env` only when local overrides are needed. Never commit
credentials or local environment files.

## Fast Git hooks and SonarQube IDE

After installing dependencies, run task hooks **in each Git worktree** used
for commits or pushes. This verifies that the Lefthook shims are active even
when a global core.hooksPath is configured. For the pre-commit/pre-push
checks and SonarQube for IDE connected-mode setup, see
[local hooks and Sonar guidance](docs/development/local-hooks-sonar.md).
The GitHub CI SonarCloud Quality Gate remains authoritative.

## Quality Gates

Run the focused checks while developing:

```bash
pnpm run format:check
pnpm run lint
pnpm run typecheck
pnpm run test:unit
```

Before opening a pull request, run the full local CI equivalent:

```bash
task ci
```

See [`docs/testing.md`](docs/testing.md) and [`docs/development/testing-policy.md`](docs/development/testing-policy.md) for the test layers and test expectations, and [`docs/repository-operations.md`](docs/repository-operations.md) for release and maintenance policies.

## Add a tool in an afternoon

The server is deliberately structured so that adding a capability is a one-module,
one-registry-entry change. Start with [`docs/development/architecture.md`](docs/development/architecture.md) — the
five-layer map and the **"How to add a new tool"** section are the authoritative
walkthrough. The short loop:

1. **Implement** the tool inside the matching `src/kicad_mcp/tools/*.py` module's
   `register(mcp)` (decorated with `@mcp.tool()`). Keep KiCad-touching calls behind
   the adapter seam and pure logic in `utils/` so it is unit-testable.
2. **Register** the tool name under the right category in `TOOL_CATEGORIES`
   (`tools/router.py`) and confirm the category is in the profiles that should
   expose it. Mark experimental tools in `EXPERIMENTAL_TOOL_NAMES`.
3. **Annotate** read-only / destructive / headless / requires-KiCad metadata via
   `tools/metadata.py`.
4. **Regenerate + verify**: `pnpm run docs:tools` and `pnpm run metadata:check`.
   The registry-consistency and tool-surface-snapshot tests flag any drift.
5. **Test** the pure logic with a unit test; gate KiCad-driving paths behind the
   KiCad-enabled CI job.

Then `task verify` must be green. Honesty rule: if a capability is heuristic,
approximate, or partial, say so in the tool name, docstring, and verdict — never
claim a precision the code does not deliver.

## Issue and pull request hygiene

Use the GitHub issue templates for bugs, feature requests, and documentation reports. Keep pull requests focused, include test evidence, update generated docs and metadata when public contracts change, and avoid attaching private board files, credentials, generated manufacturing files, or customer-specific logs.

## Pull Requests

1. Open a focused branch from `main`.
2. Add or update tests and documentation with the implementation.
3. Use a Conventional Commit title such as `fix: handle missing KiCad CLI`.
4. Confirm all required GitHub Actions checks pass.
5. Merge it yourself — comment `@mergifyio queue`, use GitHub's native "Merge when ready" / `gh pr merge --auto`, or merge directly once checks pass.

Mergify (`.mergify.yml`) automatically queues grouped safe Dependabot
updates (`safe-dependencies`) and narrowly identified standalone Debian/Python
Docker digest refreshes (`safe-docker-digests`). The latter must match the
Dependabot digest branch and title, modify only the root Dockerfile, and
must not report a minor or major version update. Other dependency updates
are not automatically queued. Renovate's pilot requires explicit approval.
Non-dependency-bot PRs enter the `maintainer` queue only when someone with
write access comments `@mergifyio queue`. All queues preserve the required
CI checks, review-thread resolution, non-draft status and serial squash
merging.

Report vulnerabilities privately through the process in
[`SECURITY.md`](SECURITY.md).
