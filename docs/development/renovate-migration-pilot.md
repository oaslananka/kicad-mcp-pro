# Renovate single-directory cutover

The staged pilot (issue #1449, closed 16 November 2026) is historical. Renovate is
active for normal npm updates only under `integrations/chatgpt-app/apps-sdk/**`.
Dependabot continues to own security updates there and ordinary updates elsewhere.
The earlier manually applied pilot label and major Dashboard approval are retired.

## Current protected automation (7 December 2026)

- Both bots' open dependency PRs automatically enter Mergify's serial queue after
  every required check passes and review threads are resolved, including major
  upgrades, without labels or operator commands.
- Renovate's own automerge and platformAutomerge remain disabled so Mergify is
  the single merge authority. The Renovate PR template may still report this.
- The five-day release age, one concurrent/hourly Renovate PR, Monday maintenance
  window, existing Dependabot security coverage, and non-overlapping update
  ownership remain in force. Lockfile maintenance and Renovate vulnerability-alert
  PR generation remain disabled.
- The compatibility hold on Docker Python 3.15+ stays in Dependabot configuration
  until the separate runtime migration is validated.
- No ruleset, release workflow, permissions or review bypass changes.

See [Dependency Management](dependency-management.md) for the current policy.
Historical pilot validation and rollback evidence are retained in #1449 and this
file's Git history. A rollback must use a protected PR and retain security updates.

## Acceptance

Verify the real bot author, automatic queue action for both bots, complete protected
checks, serial merge on current main and no duplicate version-update producer.
Failed or conflicting PRs require remediation, never bypass.
