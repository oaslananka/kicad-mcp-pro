# Release asset immutability inventory

This page maps every workflow step that creates a GitHub Release or adds,
replaces or deletes release assets. It is the working record for upstream issue
**#1179** ("release: finalize assets before enabling immutable GitHub
Releases"). It also describes the ratchet that stops new post-publication
mutations from landing while the migration is pending.

!!! warning "Scope of this page"
    The repository immutability setting is not changed by this work. No tag,
    release or publish workflow was triggered to produce this inventory. The
    tables below come from static review of `.github/workflows/*.yml` and
    `release-please-config.json`, and from the deterministic
    `scripts/check_release_asset_mutations.py` inventory. They are not live
    release evidence.

## Why the current flow is incompatible with immutable releases

GitHub immutable releases lock a release's assets and tag once the release is
published. Assets can only be added while the release is still a **draft**.
Today the repository publishes first and attaches assets afterwards:

1. CI calls `publish-release.yml` after a reviewed Release Please merge. Its
   `Publish merged Release Please versions` step runs
   `googleapis/release-please-action` with `skip-github-release: false`.
   `release-please-config.json` sets no `draft` option, so Release Please
   creates the tag **and a published, non-draft GitHub Release** for each
   released component before any asset exists.
2. The `release: published` event then starts the per-family
   publishers.
3. Each active publisher builds, attests and verifies its artifacts, then
   attaches missing assets to the already published release. The reviewed
   shared helper verifies existing target asset bytes and IDs before writing,
   never replaces an asset, and independently verifies completed uploads.

With immutability enabled, step 3 still fails whenever an asset is missing.
The former --clobber recovery behavior is removed from active upload steps;
a conflicting rebuilt artifact must not replace published bytes.

## Release families

Tag prefixes come from `release-please-config.json`. Release Please links the
versions of `mcp-server` and `mcp-npm` (`linked-versions`
plugin). `protocol-schemas` is versioned on its own.

| Family | Tag prefix | Release created by | Publisher workflows and trigger |
| --- | --- | --- | --- |
| MCP server (Python, MCPB, KiCad PCM, container, MCP Registry) | `mcp-server-v` | `publish-release.yml` (Release Please) | `publish-python.yml`, `publish-mcpb.yml`, `publish-kicad-pcm.yml`, `publish-mcp-container.yml`, `publish-mcp-registry.yml`, `release.yml` (`release: published`); other publishers also have `workflow_dispatch` recovery; Python manual main dispatch is TestPyPI only |
| npm launcher | `mcp-npm-v` | `publish-release.yml` (Release Please) | `publish-npm.yml` (`release: published`, `workflow_dispatch` backfill) |
| Protocol schemas | `protocol-schemas-v` | `publish-release.yml` (Release Please) | `publish-protocol-schemas.yml` (`release: published`, `workflow_dispatch` backfill) |
| Desktop GUI (retired; historical) | `kicad-mcp-gui-v` | Historical Release Please / `gui-release.yml` | Retired Tauri workflow; no active publisher |

The `release: published` workflows are started by the Release Please run
because it uses the release-automation GitHub App token, not `GITHUB_TOKEN`.

## Asset and mutation map

Line numbers refer to the workflow files at the time of writing. The ratchet
keys entries by workflow, job and step name, not by line number.

| Workflow : job | Step | Required assets | Command (line) | Timing relative to publication | `--clobber` | Registry or digest verification | Mutates a published release |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `publish-release.yml` : `publish` | Publish merged Release Please versions | none (creates tags and releases) | `googleapis/release-please-action`, `skip-github-release: false` (111-118) | creates the published release | n/a | n/a | **yes** (creates non-draft releases) |
| `publish-python.yml` : `build` | Attach Python evidence to GitHub Release | wheel, sdist, `kicad-mcp-pro-python-SHA256SUMS.txt`, `kicad-mcp-pro-python-sbom.cdx.json`, `kicad-mcp-pro-python-release-evidence.json` | `scripts.attach_published_release_assets --execute` | after publication; before TestPyPI/PyPI publish | no | `verify-pypi` and `verify-pypi-provenance` (153-165, 220-235); `actions/attest` (62-64) | **yes** |
| `publish-npm.yml` : `publish` | Attach npm evidence to GitHub Release | launcher `.tgz`, `mcp-npm-SHA256SUMS.txt`, `mcp-npm-sbom.cdx.json` | `scripts.attach_published_release_assets --execute` | after publication; before `npm publish` | no | `isDraft == false` source check (59); `actions/attest` (102-104) | **yes** |
| `publish-npm.yml` : `publish` | Attach npm post-publish verification to GitHub Release | `npm-published-digest.json` | `scripts.attach_published_release_assets --execute` | after publication **and** after `npm publish` (140) | no | `scripts/verify-npm-release.mjs` (144-153) | **yes** |
| `publish-mcpb.yml` : `publish` | Attach MCPB bundle and evidence to GitHub Release | `kicad-mcp-pro-<version>.mcpb`, `kicad-mcp-pro-mcpb-SHA256SUMS.txt`, `kicad-mcp-pro-mcpb-release-evidence.json` | `scripts.attach_published_release_assets --execute` | after publication | no | `targetCommitish` source check (86); `actions/attest` (164-166) | **yes** |
| `publish-protocol-schemas.yml` : `publish` | Attach evidence to GitHub Release | schemas `.tgz`, `protocol-schemas-SHA256SUMS.txt`, `protocol-schemas-sbom.cdx.json` | `scripts.attach_published_release_assets --execute` | after publication; before `npm publish` (141) | no | `isDraft == false` source check (59); `scripts/verify-npm-release.mjs` (144-153); `actions/attest` (99-100) | **yes** |
| `publish-kicad-pcm.yml` : `publish` | Attach KiCad PCM package and evidence to GitHub Release | `kicad-mcp-pro-pcm-<version>.zip`, `kicad-mcp-pro-pcm-SHA256SUMS.txt`, PCM evidence | `scripts.attach_published_release_assets --execute` | after publication | no | downloads the published zip and checks SHA256SUMS (124-150); `actions/attest` (100-102) | **yes** |

The two retired Tauri GUI mutation rows are historical only. The active
ratchet retains seven entries: one release creation and six missing-only
attachment steps. All six still count as post-publication mutations.

Workflows that read a release but do not change it:

- `publish-npm.yml`, `publish-protocol-schemas.yml`, `publish-mcp-container.yml`
  and `publish-mcp-registry.yml` check `isDraft == false` with `gh release view`.
- `publish-mcpb.yml` and `publish-kicad-pcm.yml` read `targetCommitish`.
- `gui-release.yml` (`Verify published GUI release inventory`) and
  `publish-kicad-pcm.yml` (`Verify published PCM digest`) run
  `gh release download --clobber`. Here `--clobber` only overwrites local files.
- `publish-mcp-container.yml` publishes to GHCR and signs the image digest
  with cosign. `publish-mcp-registry.yml` publishes `server.json` to the MCP
  Registry. Neither attaches release assets.
- `release.yml` runs release validation only.
- `release-please.yml` runs Release Please with `skip-github-release: true`.
  It prepares the release PR only and creates no release.

## Python production trigger boundary

A protected tag alone no longer triggers the Python publisher. The legacy
production path now starts on the published release event, verifies the
numeric Release ID, actual published state, exact tag, event and checkout
commit, and package version before building or attaching evidence. The
manual main workflow remains TestPyPI-only. The existing PyPI trusted
publisher workflow filename, environment, OIDC and provenance checks are
unchanged. This removes the tag-creation race in the legacy Python path,
but does not authorize draft-first registry publication or remove the
other autonomous published-release consumers.

## Published-release recovery without replacement

The six active attachment steps invoke the same Python module from a separate
read-only checkout of the exact workflow revision. That checkout is important
for a manual recovery from an older package tag: the reviewed upload policy
must not silently revert to the historical script. Package inputs still come
from the exact protected tag/source checkout.

The helper validates the repository, published Release ID, protected tag SHA,
local nonempty regular files, and all existing target names and asset IDs.
It compares GitHub metadata and independently downloads existing bytes by ID
before the first write. Unrelated family assets are left alone. Missing files
are uploaded by numeric Release ID without clobber; the helper rechecks live
state before each upload and independently downloads the completed target set.
A name collision or changed existing bytes stops the operation. A complete
byte-identical retry makes no upload. An interrupted upload can resume from the
same reviewed original bytes. Freshly regenerated SBOM/evidence may differ
(for example, because of timestamps or producer-run IDs); use the original
retained build artifacts for a recovery rather than overwriting history.

The default CLI is read-only; only trusted publisher/recovery workflows use
`--execute`. There is no delete, replacement, Release creation or publish
operation. Concurrent legacy writers are still possible, so these checks are
not proof of an exclusive owner lock. Registry publication, attestation
acceptance, draft-first ordering and the immutable setting remain separate
#1179 acceptance requirements.

## Ratchet: `scripts/check_release_asset_mutations.py`

The checker loads every workflow and walks each job's steps in order. It
records each step that:

- invokes the reviewed missing-only attachment module (conservatively classified as a published upload even in read-only mode);
- runs `gh release create`, `upload`, `edit`, `delete` or `delete-asset`;
- runs `gh api` with a write method (`POST`, `PATCH`, `PUT`, `DELETE`, or
  implied by `-f`/`-F`/`--input`) on a `releases` path;
- runs `curl` against `uploads.github.com`, or with a write method on a
  `/releases` path;
- uses `googleapis/release-please-action` without
  `skip-github-release: true`, `softprops/action-gh-release` or
  `ncipollo/release-action`.

A command targets a **draft** only when the same job has created the release
with `--draft` (or `draft: true`) earlier and has not published it yet. Every
command is checked in order, including repeated commands in the same step.
The draft window stays open for uploads, asset deletions and `gh release edit`
calls that keep the draft. It closes on `gh release edit --draft=<value>` for
any value other than `true` or `1` (including `$VAR` and `${{ ... }}`), and on
any other write whose effect on the draft is not known, such as a `gh api` or
`curl` write (for example `-f draft=false`). Everything else is treated as
targeting a **published** release (fail closed).

Each published-release mutation must match an entry in the
`release_asset_mutations` list in `.github/actions-policy.json`. The match key
is workflow, job, step, kind and whether `--clobber` is used. Every entry must
cite a tracking issue (currently `#1179`) and give a reason. An entry covers
exactly one matching command unless it sets `count`. The check fails when:

- a new step mutates a published release without an entry;
- an existing step changes its kind or its `--clobber` flag;
- an allowlisted step gains or loses a matching command (the match count
  differs from `count`, default 1);
- an entry no longer matches any step (stale). Remove the entry when a step is
  migrated, so the list can only shrink.

The checker runs inside `scripts/check_github_actions_policy.py`, so
`pnpm run workflows:policy`, `pnpm run workflows:security`, the CI workflow
policy job and `scripts/hook_pre_push.py` all enforce it. Run it on its own
with:

```bash
uv run python scripts/check_release_asset_mutations.py
uv run python scripts/check_release_asset_mutations.py --json  # full inventory
```

Before splitting a `run` script into commands, the checker replaces GitHub
`${{ ... }}` expressions and innermost `$(...)` or backtick substitutions with
placeholders, and checks the substituted commands on their own. It also skips
`env`, `sudo`, `xargs`, `nohup`, `nice` and `timeout` prefixes, their leading
`-` options with any separate option value (`nice -n 10`, `sudo -u bot`), and
the `timeout` duration.

Known limits: the checker parses shell text. Review these cases by hand:

- It does not follow `eval`, variables that hold `gh`, shell functions, or
  helper scripts that call the GitHub API.
- GitHub CLI and curl payload options with attached values (for example
  `-ftag_name=v1`, `--field=tag_name=v1`, `-dtag_name=v1`, and
  `--data-raw=tag_name=v1`) are classified as write requests unless an
  explicit read-only HTTP method or curl's `-G` / `--get` query mode is present.
  This is a bounded shell-argument
  recognition rule, not a complete interpreter of arbitrary scripts.
- Wrapper options that take a separate value (such as `xargs -I {}` or
  `env -u NAME`) are not understood, so the command after them is missed.
- Commands are matched by kind and count, not by their full text. Changing the
  arguments of an allowlisted command (for example the asset list) is not
  flagged.
- Draft inference is limited to a same-job draft create with a known
  **literal tag**. Only following operations that use the exact same tag
  qualify as draft writes; dynamic expressions, unrelated tags, unknown
  API writes, Release Please multi-family creates, and cross-job uploads
  never inherit the draft state. The checker reads a repository-contained
  Release Please manifest for initial creation classification only when all
  produced releases are demonstrably draft and immediately tagged.

The check is a ratchet, not a proof.

## Draft inventory prepublication gate (implemented, not yet wired)

The script scripts/check_draft_release_inventory.py provides a **read-only,
fail-closed** acceptance primitive for #1179. It does not create or publish
releases and **does not make the current published-first workflows compatible**
with immutable Releases. It is invoked by tests and explicit read-only checks
only.

The future orchestrator must produce a trusted inventory manifest from its
approved build outputs, pin that manifest's SHA-256 **outside the draft asset
directory**, attach the files to a draft without clobbering, download all draft
assets, and independently retrieve the draft's JSON and the protected tag's
dereferenced commit SHA. For example:

~~~bash
python -m scripts.check_draft_release_inventory manifest \
  --assets-dir assembled-assets --tag "$TAG" \
  --source-commit "$SOURCE_SHA" --output /tmp/release-manifest.json
# Capture the printed manifest_sha256 into a trusted, immutable CI output.
gh api "repos/$REPO/releases/$RELEASE_ID" > /tmp/release.json
# Download each authenticated draft asset by .assets[].id into downloaded-assets.
# Validate names before writing; tag-based download may exclude drafts.
TAG_SHA="$(git rev-parse "refs/tags/$TAG^{commit}")"
python -m scripts.check_draft_release_inventory verify \
  --assets-dir downloaded-assets \
  --manifest /tmp/release-manifest.json \
  --manifest-sha256 "$TRUSTED_MANIFEST_SHA256" \
  --release-json /tmp/release.json --repo "$REPO" --tag "$TAG" \
  --source-commit "$SOURCE_SHA" --tag-commit "$TAG_SHA"
~~~

The verifier rejects non-draft/previously published releases, wrong repository,
tag or source commit, missing/extra/duplicate assets, symlinks, empty assets,
changed sizes, and mismatched SHA-256 values. When GitHub supplies an asset
digest, that must match too. A completed verification **does not itself
authorize publication**: the caller still needs reviewed release provenance,
approved registries, per-family tests and attestations, and a trusted
single-writer publish transaction. Workflow and tag identities must come
from protected CI inputs, not a PR-provided string. A published v4.4.0
Release was tested and correctly rejected; a locally synthesized draft
snapshot of those same nine GUI assets passed. **No real draft publication
acceptance is claimed.**

## Partial draft retry planner (implemented, not yet wired)

The read-only script scripts/plan_draft_release_retry.py handles interrupted
draft uploads without assuming that retries are safe. It requires a reviewed,
independently pinned manifest from scripts.check_draft_release_inventory,
a protected tag SHA, a real draft release's JSON, the complete approved
build outputs and **freshly downloaded copies of every existing draft asset**.

Invoke from the repository root with python -m scripts.plan_draft_release_retry.
Inputs: --approved-assets, --downloaded-existing, --manifest,
--manifest-sha256, --release-json, --repo, --tag, --source-commit,
and --tag-commit. The command returns a machine-readable
list of preserveExisting and uploadMissingOnly. It never uploads, deletes,
replaces or publishes an asset.

If any existing asset differs from the protected manifest, is not downloaded,
has an invalid GitHub state/digest, or belongs to a published/foreign release,
the planner **fails closed**. Approved local build outputs must also match
the pinned manifest exactly; a nondeterministic retry build cannot silently
replace an existing release asset. A complete draft returns
readyForFinalInventoryCheck: true but still requires the final inventory
verifier, registry verification, attestations, and explicit publish authority.

The planner was tested on an offline synthetic partial-draft representation
of v4.4.0 GUI: the matching macOS DMG was preserved and eight missing files
were listed without any write; the actual published release was rejected.
**No real draft lifecycle or repository immutability acceptance is claimed.**

## Atomic cutover check (enabled in workflow policy)

`scripts/check_release_draft_cutover.py` ensures the transition cannot be
activated **partway through** a release. The current published-first mode remains
unchanged. If any Release Please package switches to `draft: true`, the policy
check requires draft and `force-tag-creation` for every release-producing package,
owner-invoked `workflow_call` publishers instead of autonomous
`push`, `release`, `schedule`, `workflow_run` or `repository_dispatch`
writers. Only `workflow_call` and PR validation events remain permitted
for migrated publishers; manual recovery dispatch belongs to the owner.
The check also requires retirement
of the existing published-release mutation allowlist, using exactly the same
effective policy supplied to the GitHub Actions checker (including overrides).
The draft-only credential boundary also scans all repository workflow YAML
files (including maintenance workflows). Workflow-wide contents write,
contents write outside a positively gated direct owner job, and contents
write passed to a reusable workflow are rejected. GitHub App token requests
must explicitly declare a literal contents scope; App write permissions
are reserved for positively gated direct owner jobs. Reusable calls must
use explicit reviewed secret inputs instead of inherited secrets. Existing
read-only maintenance credentials remain permitted. The owner must have
an authorize job, and the existing positive gate remains required.

These checks cover declared workflow credentials only. They do not prove
live App installation scopes, the absence of other credentials or arbitrary
script mutations, safe execution of PR-controlled code, or exclusive
ownership of a live concurrency lock. The maintenance writer migration and
registry-only tagged worker design still require separate review and
end-to-end acceptance. Published-first workflows remain unchanged.

The check is enforced by the existing GitHub Actions policy
job; it adds no new services, manual release steps, or runtime calls.

These conditions are **necessary, not sufficient** to publish: source/tag
identity, exclusive writer, registry receipts, attestations, and an actual
verified draft lifecycle are still required before moving the live publisher.
No draft creation, tag push, registry write, release publication or immutable
setting change occurs through this check.

## Serialized maintenance owner

Release preparation, dependency submission and reviewed publication now
enter the same reusable owner workflow and repository-wide non-cancelling
queue. The existing daily/manual preparation and main path-triggered/manual
dependency entry points remain read-only callers. They pass only the named
existing App secret and an explicit operation. Publication retains its
separate reviewed-CI/owner recovery authorization; a maintenance approval
cannot authorize the publication job or its draft family calls.

Preparation requires the expected same-repository caller, main workflow
reference and source SHA, and current main. The dependency route retains
the original canonical repository restriction. A queued dependency request
may select a newer main SHA only after checking forward ancestry. It
checks out that exact trusted revision, validates the snapshot identity,
and checks current main before minting the App token and before submission.
An advanced or unverifiable source at the final boundary stops submission;
a fresh main invocation is the recovery path. The existing detector and
correlator remain unchanged, and the response must confirm success and
a positive snapshot ID. No blind POST retry is added.

The maintenance writer uses only the reviewed App scopes for its operation:
preparation uses contents/pull-request write, metadata synchronization
uses contents write/pull-request read, and dependency submission uses
contents write only. The dependency caller includes pull-request read
because the shared reusable workflow also declares read-only jobs for the
other operations. Neither caller requests contents write. The old
dependency-submission workflow write allowance is removed.

The draft-only cutover checker recognizes only the exact named direct
maintenance jobs with their separate positive gates and literal scopes.
A generic maintenance approval, extra scope, competing workflow writer,
or reusable caller write cannot satisfy the guard. This is necessary
static evidence, not proof of live App permissions or queue exclusivity.
The five legacy package writers and production draft lifecycle still
require migration and live acceptance. No publication setting changes
are implied by this candidate.

### Testable owner decisions and bounded API transport

The three authorization jobs use the same standard-library Python decision
module, loaded from the exact trusted workflow source with no persisted
checkout credential. It validates the operation, caller, event, repository,
main ref and source/workflow SHA. Manual publication still requires both
owner actors; automated publication still requires exactly one reviewed
release PR merge and the trusted CI caller. Ordinary main merges remain
non-publishing no-ops. Metadata read retries are bounded.

Dependency submission loads the same reviewed gate from a separate exact
owner-source checkout before minting the App token. It checks the snapshot
identity again, reads current main, sends at most one POST, and requires
a positive successful receipt. The transport is fixed to api.github.com,
with certificate and hostname verification, no ambient proxy, reviewed
endpoint shapes, bounded response and snapshot sizes,
no redirects or automatic POST retry. Failure diagnostics never include
credentials or response bodies. The unit tests inject API responses directly
into the actual decision functions instead of evaluating shell scripts.
Live queue ownership, credential scopes and API execution still require
acceptance; the refactor does not enable draft-first publication.

## Isolated release PR metadata synchronization

The release preparation workflow retains its scheduled and manual
non-publishing triggers. The Release Please job captures exactly one
open same-repository release PR and its head SHA. A separate read-only
runner checks out that SHA, runs the canonical metadata generator, and
transfers a proposed patch. It does not receive the release App secret.

A fresh writer runner checks out the workflow's trusted main source.
It fetches the exact PR head, checks PR identity and freshness, applies
the bounded patch to a separate Git index (not a PR working tree), and
validates the resulting paths and file modes before minting the App
write token. Only modifications to existing canonical generated files
are permitted; changes to the initializer and lockfile must be exactly
the project-version refresh. Dependency changes are rejected. The
writer rechecks the PR head, creates a commit with the validated tree
and exact parent, and uses a normal push to the fixed release PR branch.
An empty delta skips the writer; concurrent drift fails closed rather
than forcing an update. If an artifact is absent on a partial rerun,
rerun the entire preparation workflow.

This is isolation and a path/version boundary, not semantic approval
of generated metadata, proof of live writer exclusivity, or permission
to publish. Generated contents still require protected release PR
review and CI. Live owner queue and maintenance execution remain
separate acceptance work. A replay of the historical 4.26.1 sync delta
reconstructed the exact existing commit tree locally; the changed
workflow still needs live non-publishing acceptance after review.

## Proposed draft-first orchestration (design only)

The design below covers the remaining acceptance criteria of #1179. It is not
implemented. No workflow YAML was changed for it, and every assumption marked
*unverified* must be checked against the pinned action and current GitHub
documentation before migration.

1. **Draft creation.** `publish-release.yml` keeps Release Please as the only
   release creator but sets `"draft": true` in `release-please-config.json`.
   Release Please does not push a tag for a draft release by default. The
   pinned `googleapis/release-please-action@45996ed1…` must therefore also
   support `force-tag-creation` (verified in the upstream schema), or the tag must be created by
   a separate, reviewed step at the same commit. Tags stay protected by
   `.github/rulesets/release-tags.json`.
2. **Attach to the draft.** Each family becomes a reusable workflow
   (`workflow_call`) that takes the tag and release id. It builds, attests and
   verifies its artifacts, then attaches them to the draft with
   `gh release upload` **without** `--clobber`. A name collision then fails
   loudly instead of silently replacing evidence.
3. **Registry ordering.** PyPI, npm, GHCR and the MCP Registry are published
   before the GitHub Release leaves draft, or are gated on the asset inventory
   check. Post-publication evidence that cannot exist before the registry
   upload, such as `npm-published-digest.json` from `publish-npm.yml`, moves
   to `actions/attest` attestations and workflow artifacts, or is computed
   before the draft is published.
4. **Inventory verification.** A final job in `publish-release.yml` downloads
   the draft's assets and checks them against each family's expected list and
   SHA256SUMS. The checks reuse the existing `verify-local` and
   `verify-published` helpers.
5. **Publish.** Only after verification does the job run
   `gh release edit <tag> --draft=false`. The release is then complete and
   immutable.
6. **Remove races and re-point consumers.** The `gh release create` fallback
   in `gui-release.yml` is removed. Draft releases do not emit
   `release: published`, and with draft creation the tag push may move to the
   publish step (*unverified*). So `push: tags` and `release: published`
   publishers become `workflow_call` callees of `publish-release.yml`, and only
   consumers that read a finished release keep listening to
   `release: published`.
7. **Recovery and backfill.** Recovery never clobbers a published asset. A
   failed draft is deleted and rebuilt. A published release that is missing
   assets is superseded by a new patch release instead of being edited.

**Ratchet during migration.** The checker does not yet understand this design,
so migrating a family is not just a matter of deleting allowlist entries:

- The Release Please create step now reads its checked-in manifest config.
  Classification is draft-only when each release-producing package declares
  or inherits BOTH draft=true and force-tag-creation=true. Missing, invalid,
  dynamic, escaped or symlinked-outside configuration is treated as published.
  The production config still does not enable either setting, so its legacy
  release-creation mutation remains allowlisted.

- A `workflow_call` callee that attaches to a draft made by its caller is
  classified as targeting a published release, because draft state is tracked
  only within one job. A compliant upload without `--clobber` is reported as a
  new mutation, and the old `clobber: true` entry is reported as stale.

The first migration tranche now supports tag-safe Release Please
draft classification, but deliberately does NOT exempt generic callee
uploads to drafts created in a different job or workflow. Such uploads still
look published without a verified protected release ID, explicit source/tag
identity, independent inventory checks and single-writer orchestration. A
future reviewed target contract must prove all of those preconditions before
any production allowlist entries can be retired. Any draft asset upload using
the clobber option is rejected by this ratchet even within a single job.

Once a declared-draft mechanism exists, delete each family's old
entry when it migrates. The ratchet reports an entry as stale until then.

The upstream Release Please manifest documentation explicitly supports
both draft and force-tag-creation for safe tag creation. This is static
classification only, not a live release lifecycle test:
https://github.com/googleapis/release-please/blob/main/docs/manifest-releaser.md

At the future draft-first cutover, the owner workflow must also preserve its
repository-wide `publish-release` concurrency group with
`cancel-in-progress: false` and `queue: max`. Without the stable group,
runs may overlap; with cancellation, an in-progress release may be interrupted;
with the default single pending slot, a newer run replaces a waiting release.
The static cutover check now requires all three conditions. The existing
published-first workflow remains unchanged, and no live writer lock or
end-to-end release serialization has been attested. Reusable callees must not
define a conflicting copy of the owner's group.

See GitHub's workflow concurrency reference:
https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency

When cutover is enabled, each family publisher must be invoked by the
single owner via `workflow_call`; a separate `workflow_dispatch` on any family
publisher fails the static cutover gate, even if it is described as a manual
recovery route. Recovery dispatch belongs on the owner orchestrator, not on
an independently writable family callee. `pull_request` validation may remain,
subject to existing untrusted-code permission controls. This is a necessary
structural check, **not** proof of exclusive writer ownership or authorization
to enable draft mode.

The production publisher and all nine legacy post-publication mutation
allowlist entries are unchanged. No releases, tags or registry artifacts were
created or modified.

## Non-goals

- The repository immutability setting is not changed by this work. Enabling it
  is a separate maintainer action, after every allowlist entry is retired.
- No tag, release or publish workflow is triggered to produce or verify this
  inventory.
- No claim is made that the draft-first design has been exercised. That
  requires live release evidence from a real release run.

### Freshness of the existing publication owner

Queued automatic release authorization must still correspond to the current
main SHA after verifying the reviewed release merge. Manual owner recovery
also rejects stale main. The publish job independently rechecks current main
using its read-only job credential immediately before the Release Please
publication action, after the authorized App token is minted. A stale or
unavailable source stops publication instead of silently acting on a newer
revision. Recover from reviewed current main, rather than replaying a stale
queued run. The final read narrows a race window; it is not an atomic main
reference lock or proof of exclusive Release ownership.

## Existing-draft asset staging (experimental; no production wiring)

The new script scripts/stage_draft_release_assets.py is a narrowly scoped
staging coordinator for **an already-created draft**. It is **not** integrated
with the current publishers. It never creates a tag or Release, changes Release
metadata, or publishes a draft.

Command-line execution is **read-only**:

1. Validate an independently SHA-256-pinned approved manifest against local
   build outputs, plus repository, numeric Release ID and reviewed source SHA.
2. Retrieve the exact draft by numeric ID via authenticated GitHub API; dereference
   lightweight/annotated tag refs and verify that the tag points to the source.
3. Download each existing asset through its numeric GitHub asset ID into a fresh
   temporary directory and verify name, state, size and SHA-256 against the pin.
4. Report the exact preserveExisting and uploadMissingOnly lists. If nothing
   is missing, run the full prepublication inventory acceptance gate.

Example, using an **isolated existing test draft**, not an existing published
production Release:

~~~bash
uv run python -m scripts.check_draft_release_inventory manifest \
  --assets-dir "$APPROVED_ASSETS" --tag "$TEST_TAG" \
  --source-commit "$REVIEWED_SOURCE_SHA" --output "$PINNED_MANIFEST"
# Pin the printed manifest SHA-256 independently in a trusted CI output.
uv run python -m scripts.stage_draft_release_assets \
  --repo "$REPO" --release-id "$EXISTING_DRAFT_RELEASE_ID" \
  --tag "$TEST_TAG" --source-commit "$REVIEWED_SOURCE_SHA" \
  --approved-assets "$APPROVED_ASSETS" --manifest "$PINNED_MANIFEST" \
  --manifest-sha256 "$TRUSTED_MANIFEST_SHA256"
~~~

The standalone CLI cannot upload, even with explicit repository and release
ID confirmation. Internal staging requires an owner recheck callback. The
server and tarball owner integrations share the same draft-first cutover,
active owner identity and protected tag checks, including before each write.
They reverify the signed producer and pinned inventory; npm and Protocol
Schemas additionally verify their exact published registry bytes. The
internal coordinator uploads only missing approved files through the numeric
Release ID, downloads them independently and applies the inventory verifier.
A partial upload leaves the Release a draft; an authorized retry revalidates
pinned artifacts, preserves matching bytes, and uploads missing files only.
These internal integrations have synthetic lifecycle tests but no production
workflow writer or independent proof of exclusive ownership yet.

GitHub operations are **not atomic** with concurrent publication. Production
callers must hold an exclusive per-release lock and prevent other publishers
from modifying the draft. This tool has **no publication mode**. A separate
reviewed finalization step must verify all family-specific registry evidence,
attestations and the draft-to-published transition before it is wired into
production. The existing nine allowlisted postpublication mutations in seven
workflows remain. These additions alone do **not** justify enabling immutable
Releases.

## Owner-run identity preflight for cross-workflow drafts (read-only)

`scripts/check_draft_release_owner.py` adds an offline-testable,
**read-only** GitHub API identity boundary for the proposed owner-driven
orchestrator. It is not connected to production publishing and has no write
flag. It accepts a numeric Release ID, protected tag and reviewed source
commit, plus an expected owner workflow run ID, retry attempt and main SHA.
It independently reads the GitHub Actions run, the Release by numeric ID,
and the protected tag ref (including annotated-tag dereference). The
owner run main commit must be the **same commit** as the approved tag target;
a merely active unrelated workflow run cannot adopt an old draft. It rejects
foreign repositories, PR/fork/other workflow origins, stale run attempts,
non-main or completed owner runs, published Releases, and changed tags.
Only an **active manual dispatch of `publish-release-draft.yml` on main** can
qualify; current production release dispatches and workflows are unchanged.

The preflight also binds the numeric owner and repository identities and
reads the reviewed repository `release-tags` ruleset by numeric ID. It
requires active tag update/deletion protection, exact coverage of the four
stable release families, no exclusions, and an explicitly empty bypass
list. A missing bypass list is not evidence of no bypass. GitHub exposes
that field only to callers with ruleset write access
([REST ruleset reference](https://docs.github.com/en/rest/repos/rules#get-a-repository-ruleset)).
This read-only maintainer diagnostic fails closed for restricted credentials;
do not grant a publishing worker ruleset write access to make it pass.
Replacing the ruleset or changing its coverage requires a reviewed update
to the pinned policy. This observation cannot prevent subsequent ruleset
changes and does not prove the tag's creation provenance.

**Identity is not a lock.** A validated owner run could still race with
another writer or a late publication. The result intentionally reports
`exclusiveWriterVerified: false` and `publicationAuthorized: false`.
Do not promote this output to a write authority, use it as an exception in
`check_release_asset_mutations.py`, or retire any of the nine legacy
entries. An eventual single owner workflow must serialize the *entire*
draft-to-publish lifecycle, with the same protected concurrency domain
for all owner-triggered writes; callees must be invoked synchronously
under that run and must recheck live draft identity immediately before
uploads. Avoid starting independent writers or attempting an unsafe
`--clobber` recovery. GitHub's Actions concurrency settings are not
independently attested by the Release or workflow-run REST responses.

Reference: https://docs.github.com/en/rest/actions/workflow-runs
and https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency

## Read-only reusable producer metadata for opt-in families

The #1179 reusable verifier (`scripts/check_draft_producer_job.py` and
`scripts/check_draft_producer_archive.py`) now recognizes five additional
artifact roles exposed by the **default-disabled** npm, GUI, container and MCP
Registry preparers:

| Opt-in preparer | Accepted Actions artifact roles | Required verified job |
| --- | --- | --- |
| npm launcher | `npm-draft-release-evidence` | `npm / prepare` |
| Desktop GUI (historical preparer) | `gui-draft-installers`, `gui-draft-evidence` | `gui / attest-and-store` |
| Container | `container-build-source-evidence` | `container / prepare` |
| MCP Registry | `mcp-registry-draft-evidence` | `registry / prepare` |

The checks require the same exact successful, manually dispatched preflight
run on protected `main`, correct run attempt, unique GitHub job identity,
successful attestation and artifact-upload steps, and the exact Actions ZIP
SHA-256 when a downloaded archive is provided. npm and GUI require the
preceding SLSA provenance step, and GUI requires **both** final artifact
uploads in the same successful job. Adversarial tests reject skipped,
duplicated, misordered or missing steps, incorrect workflow identity, and
wrong/expired/tampered downloaded archives.

**Critical boundary:** GitHub Actions job metadata cannot cryptographically
prove *which job created an artifact* or that its contents match a signed
attestation. The container role attests **build-source evidence**, not a
published image; the Registry role attests a **prepared manifest**, not a
registry publication receipt. The helpers explicitly return
`artifactProducedByThisJobVerified: false`,
`signedAttestationVerified: false`, `registryReceiptVerified: false` where
applicable, and `publicationAuthorized: false`. No release workflow was
dispatched and no uploads, tag or immutable-release setting changed.
Cryptographic package/registry receipt verification and the exclusive
draft-first publication owner remain separate #1179 requirements.

## Producer upload output binding (non-publishing preflight)

All seven reusable preparers export the numeric artifact ID and SHA-256
archive digest directly from the pinned upload action (eight output pairs,
including both Python archives). Missing files fail the upload. The
non-publishing preflight now has a read-only final receipt job which
requires every selected producer to succeed and checks the returned
IDs/digests against the corresponding GitHub artifact metadata. It rejects
missing, malformed, duplicate or unexpected output pins, wrong run,
repository, source, role, expired artifact or mismatched digest. Unselected
producers must remain skipped; optional families require the server family.
The check needs only Actions and Contents read permissions.

The preflight also downloads raw ZIPs by the exact validated numeric IDs,
using HTTPS-only bounded transfers (512 MiB and 90 seconds per archive),
then checks every SHA-256 against the original upload outputs and repeats
the artifact metadata read after hashing. Temporary raw files are removed.
The download follows the GitHub artifact redirect without sending its
GitHub authorization header to a different host. A historical schema
artifact was downloaded and hash-verified with this transport; the
new full preflight still needs live acceptance.

This is same-run output-to-metadata and raw-byte binding, not a
completed-run or run-attempt proof. It does not extract archives, verify
producer job signatures, authorize a registry upload, or grant publication
authority. The existing exact completed-run, archive, extraction and signed
package gates remain required. A later owner job can consume the same
explicit ID/digest outputs without discovering artifacts by name alone.
Production package publishers and legacy mutation allowances are unchanged.

## Signed server preparation bundle

The non-publishing preflight now assembles the entire server family after
the selected producer output IDs and archive digests are verified. It
extracts only the exact expected ZIP members using the existing bounded
extraction logic and validates the four required producer archives.
Python wheel and sdist, MCPB and PCM are checked against their respective
reusable signer workflows, exact source SHA, main source ref and signed
run ID/attempt. All four package digests must equal their entries in the
assembled eleven-file inventory; the manifest and staged bytes are
rechecked after signature verification.

The final read-only job exports the manifest SHA-256 and stores a
one-day preparation artifact, including the inventory and report, with
its own upload ID and digest. An invalid or incomplete server family
does not produce an approved bundle. A downstream owner must verify
these pins and recheck its own live draft/lock/registry boundaries.
This is not proof of the exact producing job or completed caller run,
all sidecar signatures, registry publication, exclusive writer ownership
or permission to publish. Optional schema/npm/container/registry roles
still receive only their raw archive checks here. The existing
completed-run checks and registry-specific acceptance remain required.

A historical PCM release package was independently downloaded, extracted
and verified with the legacy signer profile and exact tag/run/attempt.
That confirms the byte and signature verification tools against a real
package, not live execution of the new reusable signer path. All legacy
publishers, mutation allowances and published-first settings remain
unchanged until the complete owner cutover is accepted.

## Read-only owner server inspection

The central Publish Release workflow has a separate manual
`inspect-server` operation in the existing repository-wide owner queue.
Only the original and triggering owner on exact canonical current main
can use it. Choose that operation explicitly: the existing default
`publish` recovery route is unchanged, and rejects inspection inputs.
The preflight job summary supplies the six preparation fields. Supply
the numeric ID of an existing unpublished server draft separately.
The preparation must have succeeded on the exact selected main SHA and
its artifact must not have expired.

Inspection downloads the pinned bundle by ID, independently checks
completed reusable preflight run/attempt and archive metadata, extracts
only the eleven known assets and two metadata files, checks the separate
manifest digest and all local bytes, and cryptographically re-verifies
four staged package subjects against the exact reusable signer and
invocation. The preparation report is not a trust authority.
The existing draft reconciliation helper independently downloads
already present assets and lists preserved and missing files, with
upload execution explicitly false. No App token is minted, no Release
or registry write is available in this route, and temporary files are
removed. A published or retargeted draft, unknown asset or changed byte
fails closed.

Because the owner is also a reusable workflow, each of its three
callers declares the union of the owner's explicit read-only permissions
(contents, pull requests, Actions and attestations). GitHub validates
the reusable permission boundary even for conditionally skipped jobs.
No write scope is added to a caller. A regression test checks all caller
permission declarations against the owner's job-level requirements.

This is a read-only owner consumption path, not a draft lifecycle
implementation. Current-main movement, missing artifact pins or inability
of the read-only workflow token to read a draft stops inspection.
Live caller, token access and reusable signature acceptance remain
unverified. No legacy publisher has been retired, and the result does
not grant any upload, exclusive-writer or publication authority.

## Guarded server staging integration (not enabled)

The server consumer also has an internal staging integration for the future
exclusive owner. The public inspect-server CLI remains read-only and there
is no workflow writer calling the new function yet.

Before accessing a draft, the staging path requires explicit draft-first
and immediate-tag configuration for every release-producing package and
a successful full static cutover check using the on-disk mutation policy.
A successful published-first policy check is not sufficient. It verifies
the active owner run and exact protected-tag/draft identity, reuses the
independently pinned bundle and signed package checks, and reconciles only
missing assets. The owner and static cutover prerequisites are rechecked
before every individual upload, before final inventory download and after
the integrated staging result. An invalid or completed owner stops the
next upload. A subsequent independently approved attempt re-verifies the
existing bytes and adds only missing assets; unknown results are not
blindly retried. No overwrite, delete or publication operation is added.

The integration tests exercise all eleven assets, preserving an existing
matching asset, stopping after one accepted upload, and completing only
the remaining assets on a fresh attempt. A successful result still
reports no exclusive-writer or publication authorization. These checks
cannot prove live concurrency ownership, App installation scopes or
registry receipts. The production workflow must not invoke this path
until those boundaries and the remaining legacy writer retirement are
completed and accepted.

## Exact stable release-family inventory gate (implemented; not wired)

The read-only family gate validates mandatory asset **roles**, rather than
allowing an otherwise internally consistent manifest to omit an entire
producer family. Supported stable tags are mcp-server-v*, mcp-npm-v*,
protocol-schemas-v* and kicad-mcp-gui-v* with exact numeric semver.
The approved manifest must be SHA-256-pinned **outside its artifact folder**
by a trusted owner job, and must bind the protected tag and source commit.

The reviewed roles match workflow outputs and the published v4.4.0 release
inventory observed on 2026-10-25. The protocol-schemas list derives from
its workflow; no protocol-schemas-v4.4.0 GitHub Release was present.
Missing, duplicate, cross-version, malformed or extra assets are rejected.
Prerelease names and future format changes require explicit review.

Usage (read-only):

    python -m scripts.check_release_family_inventory \
      --manifest "$MANIFEST" --manifest-sha256 "$OWNER_PIN" \
      --tag "$TAG" --source-commit "$SOURCE_SHA"

This gate only verifies role coverage **inside the manifest**. Its JSON
explicitly denies live draft asset integrity, registry verification, signed
attestations, exclusive writer locks and permission to publish. The future
owner must separately run the authenticated draft-byte inventory verifier,
check all attestation and registry evidence, and establish serialized writer
authority before any final publication. No existing workflow is automatically
rewired and the nine allowlisted legacy mutations are unchanged.

## Combined owner-and-draft readiness handoff (read-only; stacked behind #1462)

The experimental script scripts/check_draft_release_owner_readiness.py composes
three independent checks, without mutating remote state: the pinned
per-family role contract, the authenticated active publish-release-draft.yml
owner-run identity, and a live draft inventory downloaded from GitHub by
each verified numeric asset ID into an isolated temporary directory.
The shared staging reader now validates the complete remote asset name and
unique positive numeric-ID snapshot before starting any download; unknown
names, duplicate names and duplicate/invalid IDs cause an early failure.
GitHub asset state, size and any reported SHA-256 digest are checked
**after download**, together with downloaded file bytes, against the
independently pinned manifest by verify(...). It verifies the active
owner run and matching draft/tag identity a second time after the downloads,
so a detected mid-verification publication or owner change fails closed.

Run this with trusted active owner inputs and a maintainer credential that
can read the complete ruleset. It is not yet a production worker gate:

    python -m scripts.check_draft_release_owner_readiness \
      --manifest "$MANIFEST" --manifest-sha256 "$OWNER_PIN" \
      --repo "$REPO" --release-id "$NUMERIC_RELEASE_ID" \
      --tag "$TAG" --source-commit "$SOURCE_SHA" \
      --owner-run-id "$GITHUB_RUN_ID" \
      --owner-run-attempt "$GITHUB_RUN_ATTEMPT" \
      --owner-head-sha "$GITHUB_SHA"

Only gh api GET and authenticated asset download operations are used by
this command. A successful result reports exact asset role and read-back
integrity plus owner identity and observed tag protection. It explicitly reports false for
exclusiveWriterVerified, registriesVerified, attestationsVerified, and
publicationAuthorized. Repeated reads cannot prove lock ownership or prevent
races after the final read. The owner must acquire/reuse a single workflow-level
concurrency group across the complete lifecycle (including former family
writers), independently check registry/attestation provenance and authorize a
final publish transaction. This gate is deliberately not called from
production workflows yet; no real draft E2E acceptance is claimed.


## Signed Python worker input manifest (read-only, not wired)

The Python worker must verify the two exact distribution files **before**
registry publication. Do not use the final per-family draft inventory as
the pre-publication request: final registry receipts are not available yet.

The owner-side generator emits canonical unsigned JSON to stdout:

```bash
python -m scripts.check_signed_python_handoff generate \
  --directory "$DIST" --tag "$TAG" --source-commit "$SOURCE_SHA" \
  --release-id "$RELEASE_ID" --owner-run-id "$OWNER_RUN_ID" \
  --owner-attempt "$OWNER_ATTEMPT" --producer-run-id "$PRODUCER_RUN_ID" \
  --producer-attempt "$PRODUCER_ATTEMPT" --producer-artifact-id "$ARTIFACT_ID" \
  > python-worker-manifest.json
```

The future owner must attest these exact bytes under the reviewed
`publish-release-draft.yml` workflow and separately pin the manifest SHA-256.
The read-only verifier accepts the same identity arguments with operation
`verify`, plus `--manifest python-worker-manifest.json` and
`--manifest-sha256 "$OWNER_PIN"`. Expected IDs, tag, source and pin must
come from a trusted caller, never from the downloaded request itself.
The verifier reconstructs canonical bytes from those inputs and the exact
wheel/sdist files, rejects other files and links, and verifies the signed
subject with the existing patched GitHub CLI SLSA gate (repository, owner
signer, main ref, source digest and exact invocation in both certificate
and predicate). It rechecks manifest and package bytes after verification.

This is a format and verifier contract, not a deployed signature issuer.
The current production workflows do not generate this manifest or grant
new permissions. A successful verification binds the requested draft,
tag, producer artifact and target worker workflow to a signed owner
invocation; it does not independently verify live tag protection, active
owner, artifact metadata, dispatched child, individual package provenance,
registry receipt or exclusive writer. The child run ID is assigned only
after dispatch and must be bound independently by the owner and worker.
All those checks remain mandatory before a production cutover. No new
credential or ruleset write permission is needed by this verifier.

### Live signature-only rehearsal (non-publishing)

After the reviewed workflow reaches main, the repository owner can manually
run **Signed Python handoff rehearsal (non-publishing)**. This is separate
from the existing cross-workflow transport rehearsal. The signing job creates
two deliberately invalid text fixtures named as distributions for the
synthetic version 0.0.0 and a clearly marked rehearsal envelope containing
the production-shaped request with synthetic Release/producer identifiers.
It attests only that envelope under the dedicated rehearsal signer. The
independent read-only job downloads the exact numeric artifact ID from the
same run and verifies the owner job's separately passed manifest pin,
exact package bytes, source commit, workflow signer and signed run/attempt.
It checks the manifest and package bytes again after verification.

Only the signing job has OIDC, attestation and artifact-metadata write scopes,
with no production environment, registry, Release or dispatch permission.
The verifier uses the existing patched GitHub CLI requirement (at least
2.102.0); a missing or invalid signature, CLI or digest fails closed.
Artifacts expire after three days. The production verifier retains its
separate fixed signer and rejects the rehearsal envelope. A successful
rehearsal proves real signing/verification of synthetic bytes in separate
jobs, not the production owner signer, an independently dispatched worker,
protected tag, actual Release, registry receipt or exclusive writer.
No tag or Release is created and no package is installed or published.
Do not dispatch until the workflow has passed review and merged to main.

### Maintainer-side owner and producer binding (read-only)

Before any future Python worker dispatch, the maintainer can compose the
existing owner and producer checks with the signed request:

```bash
python -m scripts.check_python_handoff_owner_binding \
  --directory "$DIST" --manifest "$MANIFEST" --manifest-sha256 "$OWNER_PIN" \
  --downloaded-zip "$PRODUCER_ZIP" --tag "$TAG" --source-commit "$SOURCE_SHA" \
  --release-id "$RELEASE_ID" --owner-run-id "$OWNER_RUN_ID" \
  --owner-attempt "$OWNER_ATTEMPT" --producer-run-id "$PRODUCER_RUN_ID" \
  --producer-attempt "$PRODUCER_ATTEMPT" --producer-artifact-id "$ARTIFACT_ID" \
  --producer-job-id "$PRODUCER_JOB_ID"
```

To prepare the unsigned bytes before the future owner signs them, use
the same command with `--prepare` instead of `--manifest` and
`--manifest-sha256`. The preparation mode checks the same separate
completed reusable producer, active owner, draft and tag rules,
safe ZIP and both producer signatures. It compares local package
digests, repeats the live producer and owner checks, and rehashes
the downloaded ZIP and packages before returning canonical unsigned
bytes on stdout. It does not sign, dispatch, upload or publish.
The future owner must independently pin and sign those exact bytes,
then run the signed verification with the independent pin.
Use private staging and recheck immediately before signing; the
read-only checks are snapshots, not a writer lock.

All expected identities and the manifest pin are independently supplied.
The diagnostic accepts only the separate completed reusable preflight
producer profile, not the legacy publisher or a synthetic rehearsal.
It checks the active production owner, draft and observed protected tag
rules; exact producer repository, run, attempt, job and artifact; safe ZIP
inventory and each package's signed provenance; and the production owner's
signed manifest. It compares the producer package digests to the
manifest's exact wheel and sdist digests, then repeats producer run/archive
identity and active owner/draft/tag checks and rechecks request bytes.
A valid signature over different owner-approved package bytes is rejected.

Run only with an already authorized maintainer credential that can read
the full tag ruleset, including bypass actors. Never grant ruleset-write
access to the registry worker. This command is not called by production
workflows yet. Unsigned preparation is implemented; no production signing workflow
or live draft acceptance is claimed. Success does not prove which job uploaded the artifact, an
independently dispatched child, registry receipts, exclusive writer lock
or publication authorization. A race after the final read remains possible.

### Post-dispatch signed worker binding (not wired)

The owner must not guess a child run ID from a workflow name or timestamp,
and the Actions bot identity alone does not identify the dispatching owner.
The GitHub REST API version 2026-03-10 returns a run ID from a successful
workflow dispatch and accepts a tag reference. After the exact successful
dispatch response, the reviewed owner will create a second canonical record
(`python-worker-dispatch.json`) binding the child run ID and attempt 1 to
the original signed request's digest and all release/owner/producer identity
fields. It must attest this record under the same production owner
workflow and invocation. An ambiguous dispatch response must fail closed;
do not blindly retry the dispatch.

The maintainer-side command above also accepts
`--prepare-dispatch "$WORKER_RUN_ID"` together with the signed manifest
and independent pin (not `--prepare`). It emits canonical unsigned
dispatch bytes on stdout only after checking the exact returned child
before and after signed owner/producer verification, repeating live
owner/draft/tag and producer identity checks, and rechecking ZIP, manifest
and package bytes. The child may be in a known nonterminal state while
the owner prepares the record; the worker still must be in progress to
verify it. The caller must obtain the run ID from the exact dispatch
response, not a search result. This mode does not establish causality
or sign, dispatch, upload or publish.

For pre-dispatch API body preparation, use the same signed-manifest
verification command with `--prepare-inputs` (without
`--prepare-dispatch`). It verifies the owner, producer and signed
manifest before emitting JSON with the exact release tag as `ref` and
nine string-valued selectors under `inputs`: tag, source_commit,
release_id, owner_run_id, owner_attempt, producer_run_id,
producer_attempt, producer_artifact_id and manifest_sha256. It does
not dispatch anything or establish dispatch causality. The caller must
supply the manifest pin independently and use the exact returned worker
run ID for subsequent binding preparation.

The worker-side library `scripts.check_signed_python_dispatch_binding`
validates the signed record, the exact active owner and child run metadata,
numeric repository and bot identity, and the live tag commit. The expected
runtime ref, commit, run ID and attempt must originate from trusted Actions
context. The original request and exact package bytes are checked using
the manifest digest bound in the second record. Both signatures and
request bytes are verified before returning, with repeated live run/tag
checks. All expected identity inputs must be independently established;
the library does not discover them from an untrusted artifact.

Keep the complete draft and protected-tag ruleset check on the maintainer
side. GitHub documents draft listing visibility as requiring push access;
the worker must not receive contents-write or ruleset-write merely to
read draft metadata. Worker-side tag resolution is not proof of ruleset
enforcement. The library requires only run/tag reads and signature
verification, and explicitly denies dispatch causality, independent draft
and protected-tag verification, producer artifact verification, registry
receipt verification, exclusive writer and publication authorization.
The producer package verification remains a separate maintainer gate.

The production signature issuer, bounded artifact discovery and wait,
real tag-dispatch acceptance, worker receipt and publishing integration
are not implemented by this library. Existing main-ref transport and
signature-only rehearsals are not evidence of a production tag dispatch.
Never invoke an existing publishing workflow as a rehearsal. Validate the
exact tag-dispatch API shape with a reviewed non-publishing acceptance
path before relying on it. A race after the final read remains possible.

References: [workflow dispatch API](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event),
[release visibility](https://docs.github.com/en/rest/releases/releases#list-releases),
and [GITHUB_TOKEN dispatch behavior](https://docs.github.com/en/actions/concepts/security/github_token).

#### Exact-run delivery of the signed request

The future owner stores only the two signed JSON records together in an
immutable Actions artifact named
`python-worker-request-<owner-attempt>-<worker-run-id>`.
The original package files remain in the independently verified producer
artifact. The worker uses its own Actions runtime (repository, event,
tag ref, SHA, run ID and attempt), and independently supplied owner,
producer, Release and manifest-pin inputs:

```bash
python -m scripts.check_python_worker_request_delivery discover \
  --tag "$TAG" --source-commit "$SOURCE_SHA" --release-id "$RELEASE_ID" \
  --owner-run-id "$OWNER_RUN_ID" --owner-attempt "$OWNER_ATTEMPT" \
  --producer-run-id "$PRODUCER_RUN_ID" --producer-attempt "$PRODUCER_ATTEMPT" \
  --producer-artifact-id "$PRODUCER_ARTIFACT_ID" --manifest-sha256 "$OWNER_PIN"
```

Alternatively, replace **all** manual identity flags with
`--from-event`. The diagnostic reads the exact string input schema from
the Actions-provided `GITHUB_EVENT_PATH` (bounded to 1 MiB, no linked
file or duplicate JSON keys), and compares its tag and source with the
worker runtime. Numeric IDs are canonical positive ASCII decimal
strings, and owner and producer must be distinct. The worker run ID
and attempt still come only from the worker runtime. Both modes retain
the existing live run/tag and signed-record checks; dispatch selectors
are not authority. No production workflow has been wired to this
contract yet.

The diagnostic only accepts an untruncated run-scoped artifact listing
(up to 100 entries), one exact matching name and matching individual
artifact metadata, including repository IDs, owner run and source, size
and digest. Download the returned numeric artifact ID using the GitHub
artifact ZIP endpoint. Run the same command with `verify` instead of
`discover`, adding `--artifact-id "$REQUEST_ARTIFACT_ID"`,
`--archive "$DOWNLOADED_ZIP"` and `--directory "$DIST"`.
The verifier independently rereads metadata and requires the ZIP's exact
digest and size (maximum 64 KiB). Only the two named, nonlinked JSON
members are accepted, at most 16 KiB each. The private temporary files
are removed after checking both production-owner signatures, local
packages and exact child/owner/tag identity. The archive metadata,
archive bytes, package bytes and live identities are checked again
before returning.

Before downloading producer packages, use `verify-request` with the same
independently supplied identity arguments, artifact ID and downloaded
request ZIP, but **without** a package directory. It validates the exact
archive, both owner signatures and canonical manifest inventory (exact
versioned names, positive integer sizes and lowercase SHA-256 digests),
then repeats live identity and artifact checks. This preflight sets
`signedOwnerManifestVerified` and `signedDispatchBindingVerified` to true
but leaves `packageBytesVerified`, `producerArtifactVerified` and
`publicationAuthorized` false. It does not authorize installation or
publication. After independently verifying and extracting producer
packages, the full `verify` operation remains mandatory. Numeric CLI and
Actions runtime IDs must be canonical positive ASCII decimal strings
(up to 15 digits); input selectors are not trusted merely because they
parse successfully. The caller still needs to establish the dispatch
inputs and independent pin outside the downloaded artifact.

After request preflight and safe producer extraction, use
`verify-producer` instead of full `verify`, adding
`--producer-job-id "$PRODUCER_JOB_ID"` and
`--producer-archive "$PRODUCER_ZIP"`. The job ID is a separate
selector from the completed producer run, not authority from the request
ZIP. The worker first verifies the exact owner request and local package
bytes, then the separate completed reusable producer run, the approved
job and its successful attest/upload steps, exact artifact metadata and
ZIP (maximum 512 MiB), and both package SLSA signatures. It matches
the signed producer digests to the independently pinned owner manifest
and repeats producer job, artifact, live owner/child/tag and local byte
checks. This needs only read-side run, tag, artifact and attestation
access. It reports producer artifact and package signature verification,
not proof that a particular job uploaded the artifact. Draft Release,
protected-tag ruleset, registry, exclusive-writer and publication
authority remain unverified by the worker. Neither this diagnostic nor
its predecessors download, install or publish packages. A caller must
use a separate request preflight before downloading the producer archive.

Alternatively, `fetch-producer` combines request preflight, bounded
producer download, safe extraction and full producer verification. Pass
the same request artifact ID and ZIP, independent dispatch selectors
(or `--from-event`), and a fresh `--directory` under an existing approved
parent. It accepts neither a producer job ID nor a producer ZIP override:
it selects one exact approved reusable job from the complete producer
attempt listing and downloads only the independently identified
artifact through the GitHub API. The download is bounded by the exact
metadata size (at most 512 MiB) and a 120-second subprocess deadline.
Private staging is cleaned on failure; the package directory is exposed
only after all signature, identity, archive and package checks pass.
A runner-owned private output parent is required in practice to exclude
concurrent writers; the final rename is not a filesystem lock. The
reported success remains diagnostic, not permission to install or
publish. No production workflow is wired to this operation yet.

Use `wait` instead of `discover` when the owner is still preparing
the request artifact. It checks live owner, child and tag identities
at each poll, and repeats those checks when the artifact appears.
Only the absence of the exact expected name in a complete listing is
retryable for artifact discovery: at most 30 polls, five seconds between unsuccessful polls.
Expired, duplicate, truncated, changed or otherwise inconsistent
evidence and API errors stop immediately. The production-shaped worker
diagnostics also wait for a verified owner to resume from a known
nonterminal job-boundary state: at most 12 polls, five seconds apart,
per paired identity check. Each poll validates the exact owner, active
worker and tag; no pending owner authorizes acceptance. Maintainer
preflight still requires an immediately in-progress owner. The caller must impose an
overall job timeout that includes API latency; the poll limit alone
does not bound wall-clock time. Discovery and wait do not attest ZIP
bytes. A future orchestration job must provide trusted expected input
provenance, the exact artifact download and safe producer extraction.
This command does not publish, install, dispatch or download files
itself; its output does not establish artifact-producing job identity,
registry or exclusive-writer authority. No production workflow invokes
it yet.

#### Integrated tagged handoff rehearsal (non-publishing)

The isolated `tagged-handoff-rehearsal.yml` owner and
`tagged-handoff-worker.yml` worker exercise real tag-dispatch transport
without invoking a production publisher. After the workflow pair has
passed review and is merged, audit the exact reviewed tree's triggers and
live tag rules; create only the dedicated non-release tag
`handoff-rehearsal-<reviewed-source-sha>` at that exact main commit.
Do not create a Release or use a production tag. Run the owner workflow
on that same main commit. An intervening main change, wrong tag, rerun
or non-owner dispatch must fail closed.

The owner dispatch job alone receives Actions write access. It dispatches
once using the versioned API's returned child run ID, never a name/time
guess or blind retry. The separate signing job prepares two deterministic
synthetic records and attests them with the rehearsal-only workflow
identity. The worker receives read-only contents, Actions and attestation
access. Dispatch supplies the numeric owner run ID as an untrusted
selector, not authorization. The worker validates its ASCII decimal
format, rejects its own run ID, and directly reads the exact owner
and worker runs and live tag. It requires the active owner workflow,
trusted actor IDs, exact source and attempts; it never searches a
filtered owner run listing. Dispatch preflight requires an immediately
in-progress owner. During delivery and receipt checks, a verified
nonterminal owner may briefly be queued between jobs. Only those
known pending states allow up to 12 polls, five seconds apart, per
identity check. Every poll checks exact owner, worker and tag identity;
acceptance still requires an in-progress owner. Terminal outcomes,
identity mismatches and API failures stop immediately. Job timeouts
bound the combined polling and API latency. The subsequently verified
signed binding must match the worker's own run ID. It waits at most 30 polls with
five seconds between absent-artifact polls. Only the exact unique
owner ZIP (maximum 64 KiB) is accepted; it must contain the two bounded
records, each at most 16 KiB. The download pipeline caps bytes and the
verifier compares exact metadata, digest and regenerated record bytes,
verifies both owner attestations, and repeats live identity checks.

The completed child returns a receipt binding the source, tag, owner
and worker IDs, request artifact ID, archive hash and both record hashes.
The owner waits at most 60 polls, checks the exact successful child and
its unique tag-scoped receipt ZIP, and compares the entire receipt against
the independently regenerated expected value. All jobs have explicit
timeouts. Rehearsal signatures and receipt checks do not authorize any
publication or establish production draft, producer, protected-tag,
registry or exclusive-writer acceptance. The integrated non-publishing tag transport, actual two-subject
attestation verification and receipt round trip were accepted in
[owner run 45753637083](https://github.com/oaslananka/kicad-mcp-pro/actions/runs/45753637083)
and [worker run 45753660771](https://github.com/oaslananka/kicad-mcp-pro/actions/runs/45753660771)
at source `cb93dd8e15624325bf68839b6ee7e2f6e93f6908`. The worker
observed an owner `queued` transition and recovered; both runs
succeeded and both ZIPs and signatures were independently verified
([#1179 evidence](https://github.com/oaslananka/kicad-mcp-pro/issues/1179#issuecomment-7182409358)).
No registry environment or production signing identity was used.


### npm registry readback identity and integrity

The shared npm launcher and protocol-schema verifier checks the exact package
name and version in the official registry response. The downloaded canonical
package tarball must match both the independently retained SHA-256 checksum
and the registry's canonical SHA-512 integrity value before writing evidence.
The historical digest receipt format is unchanged so retries against existing
mutable releases can reconcile identical evidence bytes. This readback does
not verify the publisher's attestation, prove exclusive writer ownership, or
authorize publication.

Both npm publishers run a read-only preflight using the reviewed workflow
revision before attaching evidence. Only an exact canonical version GET
returning HTTP 404 is treated as absent; network/authentication/rate-limit
errors, malformed metadata or mismatched existing bytes stop the workflow.
The checksum must name the exact reviewed package/version. An existing
version must pass both hashes before the job may skip publishing; the publish
step requires an explicit false result, not a missing output. Preflight has
no registry writes or automatic retries and does not replace the independent
owner authorization or registry-side protection against concurrent publishing.

### Official MCP Registry installation readback (read-only, not wired)

For a reviewed stable server release, use the manifest from its exact source tag:

```bash
python -m scripts.check_mcp_registry_readback --manifest server.json
```

This checks the active exact-version official Registry record over HTTPS and
compares the canonical repository and all three PyPI, npm and OCI package
installation contracts, including pinned release versions, registry addresses,
transport and arguments. The comparison accounts only for the observed
optional `isRequired: false` and legacy OCI `image` / `registry` omissions;
missing or modified required arguments, unexpected fields or stale package
versions fail closed. It rejects redirects, duplicate JSON keys and responses
larger than 1 MiB, with a 15-second socket timeout and no automatic retry.

This is a package discovery readback, not full server metadata equality,
artifact provenance, a signed registry receipt or proof of the publishing
identity. The result always reports `publicationAuthorized: false`. It does
not publish or activate a production workflow.

### Serialized manual draft owner (wired candidate, not activated)

The future draft owner is the separate manual-only
publish-release-draft.yml workflow. It shares the exact existing
repository-wide publish-release queue (queue=max, no cancellation).
Do not call or nest it inside the reusable owner: doing so would both
contend for the same queue and force the CI/maintenance callers to
receive signing and Actions write permissions. The existing reusable
publish-release.yml stays unchanged. The draft-run and Python owner
signature checks now pin only publish-release-draft.yml; the old owner
and rehearsal signers cannot satisfy the new production identity.

The workflow accepts the existing draft ID, reviewed server tag and
completed preparation run/attempt, and independently pinned python-dist
artifact ID and raw archive SHA-256 (listed in the preparation summary).\nIt runs only for the exact original
owner on current canonical main, first attempt, with identical workflow
and source SHA. Each fresh runner uses the locked dependencies and
independently fetches the exact producer ZIP and verified package bytes.
No release/App/admin credential is minted or passed to a worker.

Four jobs prepare and sign the canonical manifest, regenerate and
verify the signed manifest before one exact API dispatch (returned
numeric child ID only), regenerate and sign the binding for that exact
child and upload both records, and reconcile the exact terminal
receipt with independent registry evidence. Only the dispatch job
has Actions write; only the manifest and request jobs can attest.
The receipt job matches the signing job's independently returned
artifact ID/digest, derives the expected receipt pin, and performs
the existing full receipt delivery verification. It cannot upload
or finalize a GitHub Release. A lost dispatch response is not retried.

This route still fails the positive draft-first prerequisite under
the current published-first configuration. The final cutover policy
must explicitly cover the new owner graph, tagged workers, other
families and exclusive writer ownership. The complete ruleset requires
bypass-actor visibility, which a restricted workflow token may lack;
the candidate must fail closed rather than mint broader credentials.
Actual token visibility, dispatch/signing timing, the bounded request
and receipt wait windows and real registry acceptance remain unqualified.
The request wait is bounded to ten minutes and 42 observations, with
three initial five-second intervals followed by fifteen-second intervals.
The terminal receipt wait is bounded to 45 minutes and 94 observations,
with three initial five-second intervals followed by thirty-second
intervals. Monotonic deadlines include the time spent in API reads;
success returned after the deadline is rejected. The enclosing owner
receipt job has a 60-minute hard timeout, leaving time for independent
producer and receipt verification. Other reviewed job limits remain
unchanged. Every poll revalidates the exact active owner/child identity;
a terminal or invalid owner stops the wait without redispatch. A runner
queue or environment approval may still exceed the budget; fail closed
rather than retry a registry write. Timing fixtures are not live acceptance. Do not dispatch a production tag until those boundaries are
reviewed and the full migration is ready. No existing production
writer has been retired by this change.

### Owner inspection of npm and Protocol Schemas drafts

Select `inspect-tarball` in the existing Publish Release workflow, on
reviewed main. Supply the exact family tag in `server_tag`, successful
reusable preparation run ID and attempt, its producer job ID, artifact ID,
independently reviewed archive SHA-256, local family manifest SHA-256, and
existing numeric draft Release ID. Obtain the family manifest pin from the
signed producer bundle verifier (`--npm-output` or `--schema-output`, with
`--archive-sha256`); inspection of either family requires the exact version
to already exist in the official registry. This is not a registry publication route.

The owner inspection reconstructs the family from the same pinned archive,
rechecks signed provenance and SBOM, independently re-reads registry bytes
for the exact approved npm family, and compares the regenerated manifest with
the independent pin before reading the draft. It reports existing and missing assets without
uploading, replacing, deleting or publishing anything. Protocol Schemas registry readback verifies the signed tarball without adding
a fourth schema asset or changing its preparation-only manifest. The workflow runs with
read-only contents, Actions and attestations permissions and does not mint a
write token. Neither inspection mode authorizes publication, nor establishes
exclusive writer ownership. The existing `inspect-server` input contract
remains available; leave `producer_job_id` empty for server inspection.

### OCI consumer-tag reconciliation

The existing container publisher builds and pushes by digest, scans both
architectures, and signs that digest before moving any consumer tag. Before
promotion, the reviewed `check_oci_release_tag.py` helper reads the canonical
public GHCR repository with pull-only authorization. It accepts a missing
exact version tag only on an explicit `MANIFEST_UNKNOWN` response; an already
matching version tag is not rewritten. A different digest or inconclusive
registry response stops promotion. After promotion, the version tag and, if
selected by the existing stable-release policy, `latest` must independently
resolve to the exact approved OCI index digest. The helper verifies the raw
index bytes and digest header without following redirects or retrying writes.

This is a necessary publisher postcondition, not an atomic registry
compare-and-swap or an exclusive-writer lock. A failed attempt can leave a
by-digest image in the registry; it does not establish publication success.
If rebuilding produces a different digest for an existing version, stop for
review rather than overwrite the consumer tag. The non-publishing cache-only
preparation still does not establish an OCI image digest. Central draft-first
publisher migration and live owner acceptance remain separate gates.

### MCP Registry publisher reconciliation

The existing official discovery publisher checks the exact version before
publishing. A matching active installation contract skips the publisher;
only the explicit official HTTP 404 `Server not found` problem response
permits a new submission. Conflicting, inactive, or inconclusive records
stop the operation. After a submission or a no-op, the exact active
installation contract must be read back successfully. The reviewed helper
comes from the workflow SHA, with its schema and documentation checks intact;
the source tag's manifest is copied inside its approved filesystem boundary
and compared byte-for-byte before any submission and before final readback.
A generic registry URL override is not accepted by this official workflow.
This is discovery reconciliation, not artifact provenance or an atomic
exclusive-writer guarantee. A successful submission with failed readback
must be reconciled on retry; it does not authorize final Release publication.

### Owner inspection of MCP Registry discovery

Select `inspect-registry` in the existing Publish Release workflow on
reviewed main. Use the exact server tag, successful reusable registry
preparation run/attempt, producer job ID, `mcp-registry-draft-evidence`
artifact ID, independently reviewed archive SHA-256, SHA-256 of the reviewed
`server.json` in `bundle_manifest_sha256`, and numeric draft Release ID.
The manifest pin in this mode is the raw source manifest digest, not the
server asset inventory digest. The inspection requires an already active
exact-version MCP Registry record. It verifies the two signed JSON subjects
and exact checksum list, requires the official dry-run payload to match the
source manifest, compares the live discovery contract, and checks draft/tag
identity. It does not prove that the three underlying package registries
contain the signed artifact bytes, or authorize registry or Release writes.

### npm launcher reusable preparation verification

The signed producer bundle verifier accepts `npm-draft-release-evidence`
only in the explicit reusable profile, with the exact `mcp-npm-vX.Y.Z`
tag namespace and `prepare-npm.yml` signer. The preparation ZIP must contain
exactly the versioned launcher tarball, `mcp-npm-SHA256SUMS.txt`, and
`mcp-npm-sbom.cdx.json`. The single checksum entry must match the tarball;
both SLSA provenance and CycloneDX SBOM must be cryptographically verified
for the exact source and producer invocation, with the signed SBOM matching
the retained JSON. An extra publication receipt in a preparation ZIP is
rejected. With paired `--npm-output` and `--archive-sha256` options, the
same verified extraction can be assembled into a local four-asset family.
The owner-side Python verifier independently reads the fixed official
registry with bounded responses and connect/read timeouts, without
subprocesses, redirects or retries. It verifies exact package identity,
SHA-256 and SHA-512 and constructs the canonical receipt directly from
verified bytes; the original three assets
must still match the retained producer inventory. A missing registry
version, readback failure, changed sidecar or existing output fails closed.
The output directory contains the four assets and a SHA-pinned manifest.
The output options for npm and schemas are mutually exclusive.
This is local acceptance only, under an existing private trusted parent;
no registry or release mutation is performed, and publication remains
unauthorized. Live reusable npm qualification and owner wiring remain
open. The historical signer profile is not extended.

### Protocol Schemas owner-side local preparation

The existing signed reusable-producer verifier can now stage the exact
Protocol Schemas family from a reviewed producer archive. Supply the exact
reusable run, attempt, job, artifact, tag, source commit and downloaded ZIP,
plus an independently retained `--archive-sha256` and a new
`--schema-output` directory under an existing approved local parent.
The same verified extraction is retained, not re-extracted from a mutable
path after signature verification. It contains the versioned tarball,
`protocol-schemas-SHA256SUMS.txt`, `protocol-schemas-sbom.cdx.json`, and a
separate `manifest.json` with its SHA-256 returned in the result. A changed
sidecar, mismatched archive pin, signature, family, or existing destination
fails closed. Local preparation additionally requires a separate verified
CycloneDX attestation for the same reusable signer, source, tarball digest
and exact certificate run invocation. The signed predicate must match the
retained SBOM JSON, not merely the tarball's SLSA provenance. The registry
receipt, exact producing-job attribution, exclusive writer, GitHub draft
upload and publication remain unverified. On the existing published
protocol-schemas-v2.2.0 release, independent read-only `gh attestation verify`
checks confirmed both SLSA and CycloneDX signatures from the legacy tagged
publisher and an identical SBOM JSON predicate. This is historical evidence
of the predicate shape, not reusable producer acceptance. The existing
verification-only command is unchanged when the two new options are absent.

### Read-only ruleset visibility qualification

GitHub's repository ruleset GET endpoint returns bypass_actors only to
clients with write access to the ruleset. A successful HTTP response
with that field omitted cannot establish that the bypass list is empty.
The production owner verifier therefore still requires an explicit
empty list; no missing-field fallback, admin token mint, or broader
workflow scope is permitted.

The existing Release Validation workflow includes an independent,
non-publishing observation on same-repository canonical pull requests.
Its ordinary job token has only Contents, Actions and attestations read.
It reads the exact release-tags ruleset and reports absent, empty,
nonempty, invalid or unavailable visibility, plus whether the existing
strict ruleset predicate passes. It emits no actor identifiers, raw
response, credential, exclusive-writer claim or publication approval.
The diagnostic may succeed while protection verification is false;
it is an observation, not a release gate. The actual read-only runner
returned absent bypass visibility, whereas the authorized operator
observed an explicit empty list. Ruleset history/version endpoints
also require Administration write access. A public ruleset projection,
current-user bypass flag, stored policy or stale signed snapshot does
not prove the complete live bypass list.

Prefer keeping privileged policy observations in the existing authorized
operator control plane, separate from build/registry runners. A future
delegation design must bind exact source, draft, tag and invocation to
independently authenticated policy evidence, recheck freshness and live
changes, and fail closed when the policy authority is unavailable. It
must preserve strict full verification at finalization. That design and
its trust/credential lifecycle are not implemented or accepted here.
Do not introduce an administrator credential into the worker, relax the
existing predicate or activate production solely on these observations.

### Static cutover boundary for the tagged Python route

The Python tagged worker and separate manual draft owner are now checked
by the existing Actions policy even while published-first mode is active.
The reviewed queue, exact owner and bot/tag/source gates, input schemas,
job dependencies, scopes, checkout, environment, outputs, and action
order/options are mandatory. The seven reviewed shell entrypoints must
match exactly; a commented-out verification, ignored failure, changed
dispatch target, extra dispatch, or altered receipt acceptance is rejected.
Action repositories are fixed and revisions must be immutable full SHAs;
the checker does not duplicate the workflow's revision pins, so reviewed
dependency updates remain possible.

The future draft-only Python profile requires both legacy publication
and TestPyPI jobs to be removed, the release event to be absent, and all
nine signed dispatch selectors to be required with no defaults. It must
not also appear as a reusable call from the older owner. A partially
removed tagged route is rejected. Other publishers still require the
existing approved reusable gates and retirement of the mutation allowlist.
Both workflow owners must preserve the same non-cancelling repository
queue. Offline fixtures exercise this necessary shape, including rejection
of a second Python route; they do not constitute a complete migration.

These are static configuration requirements only. Current real repository
configuration remains published-first, so the positive runtime cutover
gate still denies both new routes. Complete ruleset visibility, owner
authorization, other family orchestration, live immutable-release
acceptance, and retirement of the old writers remain required. Changes to
the reviewed shell entrypoints must deliberately update the policy and
adversarial tests in the same protected review.

### Tagged Python registry worker (wired candidate, not activated)

The existing trusted publisher file, publish-python.yml, now includes a
separate tagged worker route. Nine optional string selectors carry the
existing signed dispatch contract. All selectors must remain empty for
the legacy manual main/TestPyPI route. The legacy published-release
route is otherwise unchanged.

The tagged route is restricted to the canonical repository, exact
server tag and workflow/source SHA, first attempt and the GitHub
Actions bot. Its read-only verification job first checks the positive
draft-first cutover prerequisite, then validates the signed owner
manifest and exact child binding before the pypi environment is entered.
The separate publishing job independently repeats the checks, verifies
the producer archive and signed wheel/sdist, checks the existing PyPI
digests and publisher provenance, and stages only missing exact bytes.
It rechecks the owner request and staged bytes before the pinned PyPI
action, which runs only if one or two distributions are missing.
The existing workflow filename, environment and trusted publishing
identity are preserved. The live pypi environment is tag-restricted
to mcp-server-v*. This worker has no Contents write scope.

After either a successful upload or a verified zero-missing result,
the existing registry receipt helper reads the complete PyPI inventory
and verifies both distributions' publisher provenance. The worker
attests the resulting receipt and stores it under the exact
attempt/owner-scoped artifact name. The owner-side terminal receipt
delivery checks remain required. This does not prove which invocation
published an already-existing file.

The current positive cutover check denies this worker before API I/O.
The owner still needs its production dispatch/signing jobs and exact
receipt consumption, and the final static cutover policy must distinguish
the reviewed tagged worker from autonomous publishers. Legacy published
release attachment and registry jobs have not been retired. The new
route cannot be used until that complete migration and live acceptance
are finished; do not relax the cutover check or dispatch a production
tag to test it.

### Python registry receipt preparation (read-only receipt helper)

After the worker has independently verified the signed request and producer
packages, the future registry-only worker can prepare a canonical unsigned
receipt from those exact local files:

```bash
python -m scripts.check_python_registry_receipt --from-event \
  --artifact-id "$REQUEST_ARTIFACT_ID" --archive "$REQUEST_ZIP" \
  --directory "$DIST" > python-worker-registry-receipt.json
```

The command re-verifies both owner signatures, live worker/owner/tag identity,
the independently pinned manifest and exact local wheel/sdist bytes. It reads
only production PyPI over HTTPS, with no redirects, a 4 MiB response limit and
30-second socket timeout. It requires the complete two-file version inventory,
exact names, sizes and SHA-256 values, and non-yanked files. Both distributions
must have matching PEP 740 publish metadata **and** cryptographic provenance
for the reviewed repository, `publish-python.yml` and `pypi` environment
using the existing release dependency group. It repeats the registry inventory,
request archive and local manifest checks before emitting the record.

The receipt binds the exact owner, child, producer selectors, manifest pin,
request artifact ID/digest, package/version and both file digests. It is
unsigned and not an accepted receipt: publisher provenance does not prove
which worker run published the files, or that this invocation performed a
publication. Producer verification, draft/tag policy, exclusive writer
ownership and publication authorization are not established by this command.
The future owner must independently verify the worker's signed receipt and
registry evidence before final Release publication. The tagged worker candidate calls this command after the registry stage;
production activation remains blocked. Use runner-private
staging; repeated reads do not prevent races after the final check.

### Owner acceptance of a signed Python registry receipt (read-only, not wired)

Once the exact independently dispatched worker has completed successfully,
the maintainer can verify its signed receipt without authorizing publication:

```bash
python -m scripts.check_owner_python_registry_receipt \
  --tag "$TAG" --source-commit "$SOURCE_SHA" \
  --release-id "$RELEASE_ID" --owner-run-id "$OWNER_RUN_ID" \
  --owner-attempt "$OWNER_ATTEMPT" --producer-run-id "$PRODUCER_RUN_ID" \
  --producer-attempt "$PRODUCER_ATTEMPT" --producer-artifact-id "$PRODUCER_ARTIFACT_ID" \
  --producer-job-id "$PRODUCER_JOB_ID" --downloaded-zip "$PRODUCER_ZIP" \
  --manifest-sha256 "$OWNER_PIN" --worker-run-id "$WORKER_RUN_ID" --worker-attempt 1 \
  --artifact-id "$REQUEST_ARTIFACT_ID" --archive "$REQUEST_ZIP" --directory "$DIST" \
  --receipt "$RECEIPT" --receipt-sha256 "$RECEIPT_PIN"
```

All selectors and pins must be obtained independently of the untrusted receipt.
The receipt must have the canonical filename and exact canonical bytes. The
verifier requires a successful terminal child (not a pending, failed or retried
run), its exact tag source and repository identity, and a cryptographically
verified SLSA receipt signature for the reviewed worker workflow, exact tag
and source commit, and exact child invocation in both certificate and predicate.
It rechecks both signed owner records, draft and tag rules, exact producer
artifact/job/package signatures and local package bytes. It independently
reads the complete PyPI inventory and verifies both PEP 740 publisher
attestations. It repeats child/owner/request/producer/registry and local byte
checks before reporting success.

Use only an authorized maintainer credential with complete tag ruleset
visibility, and private staging. Success authenticates the receipt bytes and
independent registry evidence; it does not prove receipt artifact transport,
which job uploaded an artifact, dispatch causality, the exact PyPI publication
invocation, exclusive writer ownership, or authorization to publish. Those
flags remain false. This command does not sign, dispatch, upload or publish
anything, and is not called by production workflows. The future owner still
needs to bind receipt delivery and enforce the exclusive writer lifecycle.

### Exact worker receipt delivery (read-only, not wired)

The owner may now use `python -m scripts.check_owner_python_receipt_delivery`
with the same independent selectors, manifest/receipt pins, request ZIP,
producer ZIP and package directory as the preceding command. Replace
`--receipt "$RECEIPT"` with either:

- `--receipt-artifact-id "$RECEIPT_ARTIFACT_ID" --receipt-archive "$RECEIPT_ZIP"`
  to verify an existing archive; or
- `--fetch` to discover and download the exact receipt from the terminal worker.

The expected artifact name is
`python-worker-receipt-<worker-attempt>-<owner-run-id>` on the exact child
run. The owner requires a complete listing of at most 100 artifacts, exactly
one matching unexpired artifact, matching list/detail metadata, numeric
repository and run identity, exact tag and source commit, a valid SHA-256
archive digest and a size of at most 64 KiB. Fetch uses the existing fixed-host,
exact-ID bounded downloader (120-second timeout) in a private temporary
directory, never a caller-supplied remote URL. Both modes reject unsafe,
duplicate or additional ZIP members, require the single canonical receipt
JSON (at most 16 KiB), compare its bytes to the independent receipt pin and
run the full owner-side signed receipt and registry verification. The
artifact identity and bytes are checked again before success; temporary
files are removed on failure and success.

This proves receipt artifact delivery and signed receipt acceptance, not
which worker job uploaded the artifact or which run published to PyPI.
It does not establish an exclusive writer or authorize publication.
The production workflow is unchanged. The enclosing job must provide a
wall-clock timeout and runner-private staging; checks are snapshots, not
a distributed lock.

### Owner reconciliation without a worker-supplied receipt pin

Use the receipt-delivery command with `--reconcile` instead of
`--fetch` or the manual receipt artifact options. Omit
`--receipt-sha256` in this mode: it is generated independently from the
owner's verified request ZIP, signed dispatch and manifest, and verified
producer package bytes. The command first waits for the exact child run to
finish (at most 60 observations, five seconds between nonterminal
observations). It checks the active owner, draft and protected tag on each
observation and rejects unexpected states, failed runs and changed identities.
The enclosing job must impose its own wall-clock timeout, including API calls.

Only after verifying the owner/producer evidence and rechecking its bytes
does the owner derive the expected canonical receipt digest. The digest
alone is not a registry result or authority to publish. The command then
fetches and verifies the exact worker receipt artifact, worker signature and
independent registry evidence using the same verification as manual mode.
A conflicting or missing artifact fails closed. There is no worker-supplied
digest override in reconciliation mode, and no dispatch, retry, signing,
registry write or Release mutation. Exclusive writer verification and the
production cutover remain separate.
