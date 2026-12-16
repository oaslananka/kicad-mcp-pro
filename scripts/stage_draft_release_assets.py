"""Safely reconcile an existing GitHub draft Release without publishing it (#1179).

The default is read-only. --execute-uploads requires exact owner-run identity,
GitHub Actions workflow context and release-ID confirmation, and rechecks the
owner before each missing-only asset upload (never clobbering). It does not prove
exclusive lock ownership, create releases, edit tags or publish drafts.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess  # nosec B404 - fixed gh CLI invocation; never uses a shell
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import quote

from scripts.check_draft_release_inventory import digest, verify
from scripts.check_release_family_inventory import verify_family
from scripts.plan_draft_release_retry import _approved_manifest, _draft_metadata, plan

_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_INTERMEDIATE_INVENTORY_CHANGED = "draft asset inventory changed during upload"
_ASSET_ID_CHANGED = "draft asset identity changed during upload"


class DraftClient(Protocol):
    def release(self, repo: str, release_id: int) -> dict[str, Any]: ...

    def tag_commit(self, repo: str, tag: str) -> str: ...

    def download_asset(self, repo: str, asset_id: int, destination: Path) -> None: ...

    def upload_asset(self, repo: str, release_id: int, path: Path) -> int: ...


class GitHubCLI:
    @staticmethod
    def _gh() -> str:
        executable = shutil.which("gh")
        if executable is None:
            raise ValueError("GitHub CLI is not installed")
        return str(Path(executable).resolve())

    @staticmethod
    def _run(arguments: list[str]) -> bytes:
        # Trusted gh path is absolute; argv is passed directly without shell expansion.
        result = subprocess.run(  # nosec B603  # nosemgrep
            [GitHubCLI._gh(), *arguments], capture_output=True, check=False
        )
        if result.returncode:
            raise ValueError(f"GitHub CLI operation failed (exit {result.returncode})")
        return result.stdout

    def _json(self, route: str) -> dict[str, Any]:
        payload = json.loads(self._run(["api", route]))
        if not isinstance(payload, dict):
            raise ValueError("GitHub API response is not a JSON object")
        return payload

    def release(self, repo: str, release_id: int) -> dict[str, Any]:
        return self._json(f"repos/{repo}/releases/{release_id}")

    def tag_commit(self, repo: str, tag: str) -> str:
        obj = self._json(f"repos/{repo}/git/ref/tags/{tag}").get("object")
        for _ in range(5):
            if not isinstance(obj, dict):
                raise ValueError("invalid protected tag reference")
            sha, kind = obj.get("sha"), obj.get("type")
            if not isinstance(sha, str) or not _SHA.fullmatch(sha):
                raise ValueError("invalid protected tag object SHA")
            if kind == "commit":
                return sha
            if kind != "tag":
                raise ValueError("tag does not dereference to a commit")
            obj = self._json(f"repos/{repo}/git/tags/{sha}").get("object")
        raise ValueError("protected tag dereference exceeds maximum depth")

    def download_asset(self, repo: str, asset_id: int, destination: Path) -> None:
        with destination.open("xb") as output:
            # The only executable is trusted gh; user strings stay argv elements.
            result = subprocess.run(  # nosec B603  # nosemgrep
                [
                    self._gh(),
                    "api",
                    "-H",
                    "Accept: application/octet-stream",
                    f"repos/{repo}/releases/assets/{asset_id}",
                ],
                stdout=output,
                stderr=subprocess.PIPE,
                check=False,
            )
        if result.returncode:
            raise ValueError(f"GitHub draft asset download failed (exit {result.returncode})")

    def upload_asset(self, repo: str, release_id: int, path: Path) -> int:
        # Use the independently verified *numeric release ID*, never a tag lookup.
        # The upload API responds 422 to a name collision and never clobbers.
        url = (
            f"https://uploads.github.com/repos/{repo}/releases/{release_id}/assets"
            f"?name={quote(path.name, safe='')}"
        )
        response = json.loads(
            self._run(
                [
                    "api",
                    "-X",
                    "POST",
                    "-H",
                    "Content-Type: application/octet-stream",
                    "--input",
                    str(path),
                    url,
                ]
            )
        )
        if (
            not isinstance(response, dict)
            or type(response.get("id")) is not int
            or response["id"] <= 0
            or response.get("name") != path.name
            or response.get("state") != "uploaded"
        ):
            raise ValueError("GitHub asset upload did not confirm expected file")
        return int(response["id"])


def _valid_inputs(repo: str, release_id: int, tag: str, source_commit: str) -> None:
    if not _REPO.fullmatch(repo):
        raise ValueError("invalid GitHub repository identity")
    if type(release_id) is not int or release_id <= 0:
        raise ValueError("invalid GitHub release ID")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", tag):
        raise ValueError("invalid release tag")
    if not _SHA.fullmatch(source_commit):
        raise ValueError("invalid protected source commit")


def _downloaded_snapshot(
    client: DraftClient,
    repo: str,
    release: dict[str, Any],
    destination: Path,
    approved: set[str],
) -> None:
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise ValueError("GitHub draft assets must be a list")
    seen_names: set[str] = set()
    seen_ids: set[int] = set()
    for asset in assets:
        if not isinstance(asset, dict):
            raise ValueError("invalid remote asset metadata")
        name, asset_id = asset.get("name"), asset.get("id")
        if not isinstance(name, str) or name not in approved or name in seen_names:
            raise ValueError("unknown or duplicate GitHub draft asset")
        if type(asset_id) is not int or asset_id <= 0 or asset_id in seen_ids:
            raise ValueError("invalid or duplicate GitHub draft asset ID")
        seen_names.add(name)
        seen_ids.add(asset_id)
    # Validate the full remote name/positive-ID snapshot before downloading.
    # State, size, and digest are checked after transfer by verify(...).
    for asset in assets:
        client.download_asset(repo, asset["id"], destination / asset["name"])


def _checked_target_draft(
    release: dict[str, Any],
    *,
    repo: str,
    release_id: int,
    tag: str,
    source_commit: str,
    tag_commit: str,
) -> None:
    _draft_metadata(release, repo, tag, source_commit, tag_commit)
    if release["id"] != release_id:
        raise ValueError("draft response differs from requested release ID")


def _reconcile_snapshot(
    client: DraftClient,
    *,
    repo: str,
    release_id: int,
    tag: str,
    source_commit: str,
    approved_dir: Path,
    manifest_path: Path,
    manifest_sha256: str,
    approved: set[str],
) -> tuple[dict[str, Any], dict[str, object]]:
    release = client.release(repo, release_id)
    tag_sha = client.tag_commit(repo, tag)
    _checked_target_draft(
        release,
        repo=repo,
        release_id=release_id,
        tag=tag,
        source_commit=source_commit,
        tag_commit=tag_sha,
    )
    with tempfile.TemporaryDirectory(prefix="kicad-draft-1179-") as scratch:
        downloaded_dir = Path(scratch)
        _downloaded_snapshot(client, repo, release, downloaded_dir, approved)
        result = plan(
            approved_dir=approved_dir,
            downloaded_existing_dir=downloaded_dir,
            manifest_path=manifest_path,
            manifest_sha256=manifest_sha256,
            release=release,
            repo=repo,
            tag=tag,
            source_commit=source_commit,
            tag_commit=tag_sha,
        )
        if result["readyForFinalInventoryCheck"]:
            verify(
                directory=downloaded_dir,
                manifest_path=manifest_path,
                manifest_sha256=manifest_sha256,
                release=release,
                repository=repo,
                tag=tag,
                source_commit=source_commit,
                tag_commit=tag_sha,
            )
    return release, result


def _check_intermediate_inventory(
    release: dict[str, Any],
    expected_names: set[str],
    approved: dict[str, dict[str, Any]],
) -> None:
    """Fail before the next write if another writer changed the draft.

    This is a metadata snapshot check, not a substitute for exclusive
    ownership or the final independent asset downloads.
    """
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise ValueError(_INTERMEDIATE_INVENTORY_CHANGED)
    names: set[str] = set()
    ids: set[int] = set()
    for asset in assets:
        if not isinstance(asset, dict):
            raise ValueError(_INTERMEDIATE_INVENTORY_CHANGED)
        name, asset_id = asset.get("name"), asset.get("id")
        if (
            not isinstance(name, str)
            or name not in expected_names
            or name in names
            or type(asset_id) is not int
            or asset_id <= 0
            or asset_id in ids
        ):
            raise ValueError(_INTERMEDIATE_INVENTORY_CHANGED)
        expected = approved[name]
        if (
            asset.get("state") != "uploaded"
            or type(asset.get("size")) is not int
            or asset.get("size") != expected["size"]
            or asset.get("digest") not in (None, f"sha256:{expected['sha256']}")
        ):
            raise ValueError(_INTERMEDIATE_INVENTORY_CHANGED)
        names.add(name)
        ids.add(asset_id)
    if names != expected_names:
        raise ValueError(_INTERMEDIATE_INVENTORY_CHANGED)


def _asset_ids(release: dict[str, Any]) -> dict[str, int]:
    """Bind each observed draft asset to the specific GitHub asset ID."""
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise ValueError(_ASSET_ID_CHANGED)
    ids: dict[str, int] = {}
    for asset in assets:
        if not isinstance(asset, dict):
            raise ValueError(_ASSET_ID_CHANGED)
        name, asset_id = asset.get("name"), asset.get("id")
        if (
            not isinstance(name, str)
            or name in ids
            or type(asset_id) is not int
            or asset_id <= 0
            or asset_id in ids.values()
        ):
            raise ValueError(_ASSET_ID_CHANGED)
        ids[name] = asset_id
    return ids


def _verify_asset_ids(release: dict[str, Any], expected_ids: dict[str, int]) -> None:
    """A same-byte replacement is still a competing writer's mutation."""
    observed = _asset_ids(release)
    if observed != expected_ids:
        raise ValueError(_ASSET_ID_CHANGED)


def _recheck_batch_asset_ids(
    client: DraftClient,
    *,
    repo: str,
    release_id: int,
    tag: str,
    source_commit: str,
    approved: dict[str, dict[str, Any]],
    expected_ids: dict[str, int],
) -> None:
    """Before a subsequent upload, reject a changed draft or asset identity."""
    current = client.release(repo, release_id)
    current_tag_sha = client.tag_commit(repo, tag)
    _checked_target_draft(
        current,
        repo=repo,
        release_id=release_id,
        tag=tag,
        source_commit=source_commit,
        tag_commit=current_tag_sha,
    )
    # Exact pinned IDs include preserved and already uploaded items.
    _check_intermediate_inventory(current, set(expected_ids), approved)
    _verify_asset_ids(current, expected_ids)


def _recheck_current_owner(owner_gate: Callable[[], None] | None) -> None:
    """An upload/retry success must not outlive the trusted owner run."""
    if owner_gate is None:
        raise ValueError("draft uploads require an active trusted owner gate")
    owner_gate()


def _upload_approved_asset(
    client: DraftClient,
    *,
    repo: str,
    release_id: int,
    path: Path,
    item: dict[str, Any],
    owner_gate: Callable[[], None] | None,
    expected_ids: dict[str, int],
) -> None:
    """Bind a missing-only upload to the reviewed file bytes and GitHub ID."""
    if path.is_symlink() or path.stat().st_size != item["size"] or digest(path) != item["sha256"]:
        raise ValueError("approved asset changed before upload")
    # A previous approval never authorizes the next upload.
    _recheck_current_owner(owner_gate)
    uploaded_id = client.upload_asset(repo, release_id, path)
    if type(uploaded_id) is not int or uploaded_id <= 0 or uploaded_id in expected_ids.values():
        raise ValueError("GitHub upload did not bind a unique asset identity")
    expected_ids[path.name] = uploaded_id


def stage(
    client: DraftClient,
    *,
    repo: str,
    release_id: int,
    tag: str,
    source_commit: str,
    approved_dir: Path,
    manifest_path: Path,
    manifest_sha256: str,
    execute_uploads: bool = False,
    owner_gate: Callable[[], None] | None = None,
) -> dict[str, object]:
    _valid_inputs(repo, release_id, tag, source_commit)
    if execute_uploads:
        _recheck_current_owner(owner_gate)
    manifest = _approved_manifest(manifest_path, manifest_sha256, approved_dir, tag, source_commit)
    approved = {asset["name"]: asset for asset in manifest["assets"]}
    _, result = _reconcile_snapshot(
        client,
        repo=repo,
        release_id=release_id,
        tag=tag,
        source_commit=source_commit,
        approved_dir=approved_dir,
        manifest_path=manifest_path,
        manifest_sha256=manifest_sha256,
        approved=set(approved),
    )
    if not execute_uploads:
        return {
            **result,
            "mode": "read-only",
            "releaseId": release_id,
            "publicationAuthorized": False,
            "exclusiveWriterVerified": False,
        }
    # Recheck the live draft immediately before any write. Concurrent release
    # publication is still possible; callers MUST hold an exclusive release lock.
    baseline, fresh = _reconcile_snapshot(
        client,
        repo=repo,
        release_id=release_id,
        tag=tag,
        source_commit=source_commit,
        approved_dir=approved_dir,
        manifest_path=manifest_path,
        manifest_sha256=manifest_sha256,
        approved=set(approved),
    )
    missing = fresh["uploadMissingOnly"]
    preserved = fresh["preserveExisting"]
    expected_ids = _asset_ids(baseline)
    if (
        not isinstance(missing, list)
        or not all(isinstance(name, str) for name in missing)
        or not isinstance(preserved, list)
        or not all(isinstance(name, str) for name in preserved)
    ):
        raise ValueError("invalid draft upload plan")
    for index, name in enumerate(missing):
        if index:
            # Never continue a batch from an earlier draft snapshot. This
            # narrows the race window but does NOT replace an exclusive lock.
            _recheck_batch_asset_ids(
                client,
                repo=repo,
                release_id=release_id,
                tag=tag,
                source_commit=source_commit,
                approved=approved,
                expected_ids=expected_ids,
            )
        if not isinstance(name, str) or name not in approved:
            raise ValueError("invalid draft asset name in upload plan")
        _upload_approved_asset(
            client,
            repo=repo,
            release_id=release_id,
            path=approved_dir / name,
            item=approved[name],
            owner_gate=owner_gate,
            expected_ids=expected_ids,
        )
    final_release, final = _reconcile_snapshot(
        client,
        repo=repo,
        release_id=release_id,
        tag=tag,
        source_commit=source_commit,
        approved_dir=approved_dir,
        manifest_path=manifest_path,
        manifest_sha256=manifest_sha256,
        approved=set(approved),
    )
    if not final["readyForFinalInventoryCheck"]:
        raise ValueError("draft still has missing assets after upload")
    _verify_asset_ids(final_release, expected_ids)
    _recheck_current_owner(owner_gate)
    return {
        **final,
        "mode": "uploaded-and-verified",
        "releaseId": release_id,
        "publicationAuthorized": False,
        "exclusiveWriterVerified": False,
    }


def _owner_upload_context(
    args: argparse.Namespace,
) -> tuple[GitHubCLI, Callable[[], None]]:
    """Bind privileged draft staging to the active protected owner dispatch."""
    expected = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY": args.repo,
        "GITHUB_WORKFLOW_REF": (
            f"{args.repo}/.github/workflows/publish-release.yml@refs/heads/main"
        ),
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_RUN_ID": str(args.owner_run_id),
        "GITHUB_RUN_ATTEMPT": str(args.owner_run_attempt),
        "GITHUB_SHA": args.source_commit,
        "GITHUB_REF": "refs/heads/main",
    }
    if (
        type(args.owner_run_id) is not int
        or args.owner_run_id <= 0
        or type(args.owner_run_attempt) is not int
        or args.owner_run_attempt <= 0
        or args.owner_head_sha != args.source_commit
        or any(os.environ.get(key) != value for key, value in expected.items())
    ):
        raise ValueError("draft upload requires the exact active owner workflow context")
    from scripts.check_draft_release_owner import (  # noqa: PLC0415
        OwnerGitHubCLI,
        verify_owner,
    )

    client = OwnerGitHubCLI()

    def owner_gate() -> None:
        verified = verify_owner(
            client,
            repo=args.repo,
            release_id=args.release_id,
            tag=args.tag,
            source_commit=args.source_commit,
            owner_run_id=args.owner_run_id,
            owner_run_attempt=args.owner_run_attempt,
            owner_head_sha=args.owner_head_sha,
        )
        if (
            verified.get("identityVerified") is not True
            or verified.get("tagProtectionVerified") is not True
            or verified.get("publicationAuthorized") is not False
        ):
            raise ValueError("trusted owner gate did not verify required identity")

    return client, owner_gate


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--release-id", type=int, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--approved-assets", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--execute-uploads", action="store_true")
    parser.add_argument("--confirm-repository")
    parser.add_argument("--confirm-release-id", type=int)
    parser.add_argument("--owner-run-id", type=int)
    parser.add_argument("--owner-run-attempt", type=int)
    parser.add_argument("--owner-head-sha")
    args = parser.parse_args()
    try:
        if args.execute_uploads and (
            args.confirm_repository != args.repo or args.confirm_release_id != args.release_id
        ):
            raise ValueError("write requires exact repository and release ID confirmation")
        client, owner_gate = (
            _owner_upload_context(args) if args.execute_uploads else (GitHubCLI(), None)
        )
        if args.execute_uploads:
            family = verify_family(
                args.manifest, args.manifest_sha256, args.tag, args.source_commit
            )
            if (
                family.get("familyAssetNamesVerified") is not True
                or family.get("publicationAuthorized") is not False
            ):
                raise ValueError("complete pinned release-family inventory is required")
        outcome = stage(
            client,
            repo=args.repo,
            release_id=args.release_id,
            tag=args.tag,
            source_commit=args.source_commit,
            approved_dir=args.approved_assets,
            manifest_path=args.manifest,
            manifest_sha256=args.manifest_sha256,
            execute_uploads=args.execute_uploads,
            owner_gate=owner_gate,
        )
    except (OSError, ValueError) as exc:
        parser.exit(2, f"draft Release staging: FAIL: {exc}\n")
    print(json.dumps(outcome, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
