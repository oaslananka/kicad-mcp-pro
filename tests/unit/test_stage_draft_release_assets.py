"""No network or GitHub writes: adversarial draft staging lifecycle simulations."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, BinaryIO, cast

import pytest

from scripts.check_draft_release_inventory import digest, manifest_for
from scripts.stage_draft_release_assets import GitHubCLI, _check_intermediate_inventory, stage

REPO = "oaslananka/kicad-mcp-pro"
TAG = "mcp-server-v4.4.0"
SHA = "a" * 40


class FakeGitHub:
    def __init__(
        self, file_bytes: dict[str, bytes], *, existing: tuple[str, ...] = (), tag: str = TAG
    ) -> None:
        self.tag = tag
        self.files = file_bytes.copy()
        self.remote = {name: file_bytes[name] for name in existing}
        self.commit_sha = SHA
        self.id = 42
        self.published = False
        self.upload_calls: list[str] = []
        self.download_calls: list[int] = []
        self.tag_calls = 0
        self.release_calls = 0
        self.corrupt_download: str | None = None
        self.extra_asset: str | None = None
        self.bad_id = False
        self.stop_upload = False
        self.publish_on: int | None = None

    def release(self, repo: str, release_id: int) -> dict[str, Any]:
        assert repo == REPO
        assert release_id == self.id
        self.release_calls += 1
        if self.publish_on == self.release_calls:
            self.published = True
        assets = [
            {
                "id": 100 + index,
                "name": name,
                "size": len(payload),
                "state": "uploaded",
                "digest": "sha256:" + hashlib.sha256(payload).hexdigest(),
            }
            for index, (name, payload) in enumerate(sorted(self.remote.items()))
        ]
        if self.bad_id and assets:
            assets[0]["id"] = -1
        if self.extra_asset:
            assets.append({"id": 999, "name": self.extra_asset, "size": 3, "state": "uploaded"})
        return {
            "id": self.id,
            "url": f"https://api.github.com/repos/{repo}/releases/{self.id}",
            "tag_name": self.tag,
            "draft": not self.published,
            "published_at": "2026-10-24T00:00:00Z" if self.published else None,
            "assets": assets,
        }

    def tag_commit(self, repo: str, tag: str) -> str:
        assert repo == REPO
        assert tag == self.tag
        self.tag_calls += 1
        return self.commit_sha

    def download_asset(self, repo: str, asset_id: int, destination: Path) -> None:
        assert repo == REPO
        self.download_calls.append(asset_id)
        name = sorted(self.remote)[asset_id - 100]
        payload = self.remote[name]
        if name == self.corrupt_download:
            payload = b"malformed bytes"
        destination.write_bytes(payload)

    def upload_asset(self, repo: str, release_id: int, path: Path) -> int:
        assert repo == REPO
        assert release_id == self.id
        self.upload_calls.append(path.name)
        if self.stop_upload:
            raise ValueError("simulated GitHub transport rejection")
        if path.name in self.remote:
            raise ValueError("overwrite would be required")
        self.remote[path.name] = path.read_bytes()
        return 100 + sorted(self.remote).index(path.name)


def _case(tmp_path: Path, *, existing: tuple[str, ...] = ()) -> tuple[FakeGitHub, dict[str, Any]]:
    files = {"A.whl": b"validated wheel", "B.tar.gz": b"validated source"}
    approved = tmp_path / "approved"
    approved.mkdir()
    for name, payload in files.items():
        (approved / name).write_bytes(payload)
    pinned = tmp_path / "pinned.json"
    pinned.write_text(json.dumps(manifest_for(approved, TAG, SHA)))
    fake = FakeGitHub(files, existing=existing)
    kwargs = {
        "repo": REPO,
        "release_id": 42,
        "tag": TAG,
        "source_commit": SHA,
        "approved_dir": approved,
        "manifest_path": pinned,
        "manifest_sha256": digest(pinned),
    }
    return fake, kwargs


# Offline family inventories: complete role sets, not package signatures.
_FAMILY_ASSETS = {
    "mcp-server-v4.4.0": (
        "kicad_mcp_pro-4.4.0-py3-none-any.whl",
        "kicad_mcp_pro-4.4.0.tar.gz",
        "kicad-mcp-pro-python-SHA256SUMS.txt",
        "kicad-mcp-pro-python-sbom.cdx.json",
        "kicad-mcp-pro-python-release-evidence.json",
        "kicad-mcp-pro-4.4.0.mcpb",
        "kicad-mcp-pro-mcpb-SHA256SUMS.txt",
        "kicad-mcp-pro-mcpb-release-evidence.json",
        "kicad-mcp-pro-pcm-4.4.0.zip",
        "kicad-mcp-pro-pcm-SHA256SUMS.txt",
        "kicad-mcp-pro-pcm-release-evidence.json",
    ),
    "mcp-npm-v4.4.0": (
        "kicad-mcp-pro-4.4.0.tgz",
        "mcp-npm-SHA256SUMS.txt",
        "mcp-npm-sbom.cdx.json",
        "npm-published-digest.json",
    ),
    "protocol-schemas-v2.0.0": (
        "oaslananka-kicad-protocol-schemas-2.0.0.tgz",
        "protocol-schemas-SHA256SUMS.txt",
        "protocol-schemas-sbom.cdx.json",
    ),
    "kicad-mcp-gui-v4.4.0": (
        "linux_KiCad-MCP-Pro-4.4.0-1.x86_64.rpm",
        "linux_KiCad-MCP-Pro_4.4.0_amd64.AppImage",
        "linux_KiCad-MCP-Pro_4.4.0_amd64.deb",
        "macos_KiCad-MCP-Pro_4.4.0_aarch64.dmg",
        "windows_KiCad-MCP-Pro_4.4.0_x64-setup.exe",
        "windows_KiCad-MCP-Pro_4.4.0_x64_en-US.msi",
        "kicad-mcp-pro-gui-SHA256SUMS.txt",
        "kicad-mcp-pro-gui-sbom.cdx.json",
        "kicad-mcp-pro-gui-release-evidence.json",
    ),
}


def _family_case(tmp_path: Path, tag: str) -> tuple[FakeGitHub, dict[str, Any]]:
    from scripts.check_release_family_inventory import verify_family

    approved = tmp_path / "approved"
    approved.mkdir()
    files = {name: name.encode("utf-8") for name in _FAMILY_ASSETS[tag]}
    for name, content in files.items():
        (approved / name).write_bytes(content)
    manifest_path = tmp_path / "pinned.json"
    manifest_path.write_text(json.dumps(manifest_for(approved, tag, SHA)))
    manifest_sha256 = digest(manifest_path)
    family = verify_family(manifest_path, manifest_sha256, tag, SHA)
    assert family["familyAssetNamesVerified"] is True
    assert family["publicationAuthorized"] is False
    client = FakeGitHub(files, tag=tag)
    return client, {
        "repo": REPO,
        "release_id": client.id,
        "tag": tag,
        "source_commit": SHA,
        "approved_dir": approved,
        "manifest_path": manifest_path,
        "manifest_sha256": manifest_sha256,
    }


@pytest.mark.parametrize("tag", tuple(_FAMILY_ASSETS))
def test_all_family_drafts_readback_and_idempotent_retry(tmp_path: Path, tag: str) -> None:
    """No network: complete role set, partial upload, resume, download and digest."""
    client, args = _family_case(tmp_path, tag)
    first_asset = sorted(client.files)[0]
    upload = client.upload_asset

    def interrupt_after_first(repo: str, release_id: int, path: Path) -> int:
        if client.upload_calls:
            raise ValueError("simulated transport interruption")
        return upload(repo, release_id, path)

    client.upload_asset = interrupt_after_first
    with pytest.raises(ValueError, match="interruption"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.upload_calls == [first_asset]
    assert client.remote == {first_asset: client.files[first_asset]}
    assert not client.published

    # Resume against a fresh, independently downloaded remote snapshot.
    client.upload_asset = upload
    read_only = stage(client, **args)
    assert read_only["uploadMissingOnly"] == sorted(set(client.files) - {first_asset})
    assert read_only["mode"] == "read-only"
    assert client.remote == {first_asset: client.files[first_asset]}
    result = stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert result["readyForFinalInventoryCheck"] is True
    assert result["uploadMissingOnly"] == []
    assert client.remote == client.files
    assert client.upload_calls.count(first_asset) == 1
    assert not client.published
    assert stage(client, **args)["readyForFinalInventoryCheck"] is True


@pytest.mark.parametrize("tag", tuple(_FAMILY_ASSETS))
def test_all_family_drafts_reject_corrupted_existing_bytes_before_write(
    tmp_path: Path, tag: str
) -> None:
    client, args = _family_case(tmp_path, tag)
    first_asset = sorted(client.files)[0]
    client.remote[first_asset] = b"tampered fixture"
    with pytest.raises(ValueError, match="size|digest|bytes"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert not client.upload_calls
    assert not client.published


@pytest.mark.parametrize("existing", [(), ("A.whl",), ("A.whl", "B.tar.gz")])
def test_plan_is_read_only(tmp_path: Path, existing: tuple[str, ...]) -> None:
    client, args = _case(tmp_path, existing=existing)
    before = copy.deepcopy(client.remote)
    result = stage(client, **args)
    assert result["mode"] == "read-only"
    assert result["releaseId"] == 42
    assert result["preserveExisting"] == list(existing)
    assert result["uploadMissingOnly"] == sorted(set(client.files) - set(existing))
    assert client.remote == before
    assert client.upload_calls == []
    assert client.release_calls == 1


@pytest.mark.parametrize("existing", [(), ("A.whl",), ("A.whl", "B.tar.gz")])
def test_execute_only_missing_and_verify_fresh_draft(
    tmp_path: Path, existing: tuple[str, ...]
) -> None:
    client, args = _case(tmp_path, existing=existing)
    result = stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert result["mode"] == "uploaded-and-verified"
    assert result["preserveExisting"] == sorted(client.files)
    assert result["uploadMissingOnly"] == []
    assert result["readyForFinalInventoryCheck"]
    assert client.upload_calls == sorted(set(client.files) - set(existing))
    assert client.remote == client.files
    assert client.release_calls == 3 + max(0, len(client.files) - len(existing) - 1)
    assert not client.published


@pytest.mark.parametrize("execute_uploads", [False, True])
def test_draft_response_must_match_requested_numeric_release_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, execute_uploads: bool
) -> None:
    """A valid-looking draft for a different numeric ID is not our draft."""
    client, args = _case(tmp_path)
    release = client.release

    def unrelated_release(repo: str, release_id: int) -> dict[str, Any]:
        response = release(repo, release_id)
        response["id"] = 43
        response["url"] = f"https://api.github.com/repos/{repo}/releases/43"
        return response

    monkeypatch.setattr(client, "release", unrelated_release)
    with pytest.raises(ValueError, match="requested release ID"):
        stage(client, **args, execute_uploads=execute_uploads, owner_gate=lambda: None)
    assert client.upload_calls == []


def test_numeric_release_id_is_rechecked_between_uploads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cross-ID response between the first and second upload must stop writes."""
    client, args = _case(tmp_path)
    release = client.release

    def swapped_mid_batch(repo: str, release_id: int) -> dict[str, Any]:
        response = release(repo, release_id)
        if client.upload_calls:
            response["id"] = 43
            response["url"] = f"https://api.github.com/repos/{repo}/releases/43"
        return response

    monkeypatch.setattr(client, "release", swapped_mid_batch)
    with pytest.raises(ValueError, match="requested release ID"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.upload_calls == ["A.whl"]
    assert sorted(client.remote) == ["A.whl"]


@pytest.mark.parametrize("published_on", [1, 2, 3])
def test_publication_at_any_check_aborts(tmp_path: Path, published_on: int) -> None:
    client, args = _case(tmp_path, existing=("A.whl",))
    client.publish_on = published_on
    with pytest.raises(ValueError, match="draft|published"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    if published_on <= 2:
        assert client.upload_calls == []


@pytest.mark.parametrize("concurrent_change", ["published", "retargeted-tag"])
def test_draft_rechecked_between_sequential_uploads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, concurrent_change: str
) -> None:
    """A change after the first upload must block any second write."""
    client, args = _case(tmp_path)
    upload = client.upload_asset

    def change_after_first(repo: str, release_id: int, path: Path) -> int:
        uploaded_id = upload(repo, release_id, path)
        if len(client.upload_calls) == 1:
            if concurrent_change == "published":
                client.published = True
            else:
                client.commit_sha = "b" * 40
        return uploaded_id

    monkeypatch.setattr(client, "upload_asset", change_after_first)
    with pytest.raises(ValueError, match="draft|published|tag commit"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.upload_calls == ["A.whl"]
    assert sorted(client.remote) == ["A.whl"]


@pytest.mark.parametrize(
    "alteration",
    [
        {"name": "outside-approved.zip"},
        {"id": True},
        {"id": 0},
        {"state": "starter"},
        {"size": False},
        {"size": 999},
        {"digest": "sha256:" + "f" * 64},
    ],
)
def test_intermediate_inventory_rejects_bad_asset_metadata(
    tmp_path: Path, alteration: dict[str, object]
) -> None:
    client, args = _case(tmp_path, existing=("A.whl",))
    release = client.release(REPO, client.id)
    release["assets"][0].update(alteration)
    manifest = json.loads(args["manifest_path"].read_text())
    approved = {item["name"]: item for item in manifest["assets"]}
    with pytest.raises(ValueError, match="inventory changed"):
        _check_intermediate_inventory(release, {"A.whl"}, approved)


@pytest.mark.parametrize("assets", [None, {}, [None], []])
def test_intermediate_inventory_rejects_invalid_or_missing_asset_list(
    tmp_path: Path, assets: object
) -> None:
    client, args = _case(tmp_path)
    approved = {
        item["name"]: item for item in json.loads(args["manifest_path"].read_text())["assets"]
    }
    with pytest.raises(ValueError, match="inventory changed"):
        _check_intermediate_inventory({"assets": assets}, {"A.whl"}, approved)


def test_intermediate_inventory_allows_missing_remote_digest(
    tmp_path: Path,
) -> None:
    client, args = _case(tmp_path, existing=("A.whl",))
    release = client.release(REPO, client.id)
    release["assets"][0]["digest"] = None
    approved = {
        item["name"]: item for item in json.loads(args["manifest_path"].read_text())["assets"]
    }
    _check_intermediate_inventory(release, {"A.whl"}, approved)


@pytest.mark.parametrize("drift", ["unreviewed-asset", "changed-bytes", "next-asset-race"])
def test_batch_aborts_before_second_write_on_concurrent_asset_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, drift: str
) -> None:
    """A competing draft writer must not be followed by another upload."""
    client, args = _case(tmp_path)
    original_upload = client.upload_asset

    def competing_writer(repo: str, release_id: int, path: Path) -> int:
        uploaded_id = original_upload(repo, release_id, path)
        if len(client.upload_calls) == 1:
            if drift == "unreviewed-asset":
                client.extra_asset = "unreviewed-evidence.zip"
            elif drift == "changed-bytes":
                client.remote["A.whl"] = b"x" * len(client.files["A.whl"])
            else:
                client.remote["B.tar.gz"] = client.files["B.tar.gz"]
        return uploaded_id

    monkeypatch.setattr(client, "upload_asset", competing_writer)
    with pytest.raises(ValueError, match="inventory changed"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.upload_calls == ["A.whl"]
    assert not client.published


def test_batch_detects_same_bytes_replaced_asset_id_before_next_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recreating an approved asset with identical bytes is still a competing write."""
    client, args = _family_case(tmp_path, "mcp-server-v4.4.0")
    original_release = client.release
    first = sorted(client.files)[0]

    def replayed_asset_id(repo: str, release_id: int) -> dict[str, Any]:
        response = original_release(repo, release_id)
        if client.upload_calls:
            for asset in response["assets"]:
                if asset["name"] == first:
                    asset["id"] += 9000
        return response

    monkeypatch.setattr(client, "release", replayed_asset_id)
    with pytest.raises(ValueError, match="asset identity changed"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.upload_calls == [first]
    assert client.published is False


def test_batch_detects_replaced_preserved_asset_id_before_next_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Existing approved assets remain bound to their initial GitHub asset IDs."""
    client, args = _family_case(tmp_path, "mcp-server-v4.4.0")
    existing = sorted(client.files)[0]
    client.remote[existing] = client.files[existing]
    first_upload = sorted(set(client.files) - {existing})[0]
    original_release = client.release

    def replaced_existing(repo: str, release_id: int) -> dict[str, Any]:
        response = original_release(repo, release_id)
        if client.upload_calls:
            for asset in response["assets"]:
                if asset["name"] == existing:
                    asset["id"] += 5000
        return response

    monkeypatch.setattr(client, "release", replaced_existing)
    with pytest.raises(ValueError, match="asset identity changed"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.upload_calls == [first_upload]
    assert client.published is False


@pytest.mark.parametrize("bad_id", [None, 0, True, 999999])
def test_untrusted_upload_ack_id_aborts_remaining_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_id: object
) -> None:
    client, args = _family_case(tmp_path, "mcp-server-v4.4.0")
    first = sorted(client.files)[0]
    original_upload = client.upload_asset

    def untrusted_ack(repo: str, release_id: int, path: Path) -> object:
        original_upload(repo, release_id, path)
        return bad_id

    monkeypatch.setattr(client, "upload_asset", untrusted_ack)
    with pytest.raises(ValueError, match="unique asset identity|asset identity changed"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.upload_calls == [first]
    assert client.published is False


def test_never_replaces_corrupted_existing_asset(tmp_path: Path) -> None:
    client, args = _case(tmp_path, existing=("A.whl",))
    client.remote["A.whl"] = b"tampered"
    with pytest.raises(ValueError, match="digest|size|bytes"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.upload_calls == []


def test_independently_downloaded_bytes_are_verified(tmp_path: Path) -> None:
    client, args = _case(tmp_path, existing=("A.whl",))
    client.corrupt_download = "A.whl"
    with pytest.raises(ValueError, match="bytes mismatch"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert not client.upload_calls


def test_bad_asset_id_fails_before_download(tmp_path: Path) -> None:
    client, args = _case(tmp_path, existing=("A.whl",))
    client.bad_id = True
    with pytest.raises(ValueError, match="asset ID"):
        stage(client, **args)
    assert client.download_calls == []


def test_unaccounted_asset_aborts(tmp_path: Path) -> None:
    client, args = _case(tmp_path, existing=("A.whl",))
    client.extra_asset = "unreviewed-asset.zip"
    with pytest.raises(ValueError, match="unknown or duplicate"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert not client.upload_calls


def test_wrong_commit_aborts(tmp_path: Path) -> None:
    client, args = _case(tmp_path)
    client.commit_sha = "b" * 40
    with pytest.raises(ValueError, match="tag commit"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert not client.upload_calls


def test_partial_upload_failure_leaves_recoverable_draft(tmp_path: Path) -> None:
    client, args = _case(tmp_path)
    client.stop_upload = True
    with pytest.raises(ValueError, match="transport"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert not client.published
    assert not client.remote
    client.stop_upload = False
    assert stage(client, **args, execute_uploads=True, owner_gate=lambda: None)[
        "readyForFinalInventoryCheck"
    ]


def test_changed_local_artifact_rejected_before_upload(tmp_path: Path) -> None:
    client, args = _case(tmp_path)
    (args["approved_dir"] / "A.whl").write_bytes(b"new source")
    with pytest.raises(ValueError, match="pinned manifest"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert not client.upload_calls


def test_changed_manifest_pin_rejected_before_api(tmp_path: Path) -> None:
    client, args = _case(tmp_path)
    args["manifest_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="digest"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.release_calls == 0


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("repo", "unqualified"),
        ("repo", "owner/foo/extra"),
        ("release_id", 0),
        ("release_id", True),
        ("release_id", -1),
        ("source_commit", "abc"),
        ("tag", "name/other"),
        ("tag", "-malformed"),
    ],
)
def test_invalid_arguments_never_access_github(
    tmp_path: Path, field: str, replacement: object
) -> None:
    client, args = _case(tmp_path)
    args[field] = replacement
    with pytest.raises(ValueError):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.release_calls == 0


def test_cli_requires_exact_write_confirmation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from scripts import stage_draft_release_assets as module

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "stage_draft_release_assets",
            "--repo",
            REPO,
            "--release-id",
            "42",
            "--tag",
            TAG,
            "--source-commit",
            SHA,
            "--approved-assets",
            str(tmp_path / "approved"),
            "--manifest",
            str(tmp_path / "approved.json"),
            "--manifest-sha256",
            "a" * 64,
            "--execute-uploads",
        ],
    )

    def must_not_stage(*args: object, **kwargs: object) -> dict[str, object]:
        raise AssertionError("stage must not run without matching confirmations")

    monkeypatch.setattr(module, "stage", must_not_stage)
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2


def test_cli_matching_confirmations_allow_upload_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from scripts import check_draft_release_owner as owner_module
    from scripts import stage_draft_release_assets as module

    owner_checks: list[dict[str, object]] = []

    def fake_verify_owner(client: object, **kwargs: object) -> dict[str, object]:
        owner_checks.append(kwargs)
        return {
            "identityVerified": True,
            "tagProtectionVerified": True,
            "publicationAuthorized": False,
        }

    monkeypatch.setattr(owner_module, "verify_owner", fake_verify_owner)
    for key, value in {
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/publish-release.yml@refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_RUN_ID": "1287",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": SHA,
        "GITHUB_REF": "refs/heads/main",
    }.items():
        monkeypatch.setenv(key, value)
    _, complete_family = _family_case(tmp_path, TAG)
    approved = complete_family["approved_dir"]
    pinned = complete_family["manifest_path"]
    pinned_sha = complete_family["manifest_sha256"]
    calls: list[dict[str, object]] = []

    def fake_stage(client: object, **kwargs: object) -> dict[str, object]:
        gate = kwargs.pop("owner_gate")
        assert callable(gate)
        gate()
        calls.append(kwargs)
        return {"readyForFinalInventoryCheck": True}

    monkeypatch.setattr(module, "stage", fake_stage)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "stage_draft_release_assets",
            "--repo",
            REPO,
            "--release-id",
            "42",
            "--tag",
            TAG,
            "--source-commit",
            SHA,
            "--approved-assets",
            str(approved),
            "--manifest",
            str(pinned),
            "--manifest-sha256",
            pinned_sha,
            "--execute-uploads",
            "--confirm-repository",
            REPO,
            "--confirm-release-id",
            "42",
            "--owner-run-id",
            "1287",
            "--owner-run-attempt",
            "1",
            "--owner-head-sha",
            SHA,
        ],
    )
    assert module.main() == 0
    assert calls == [
        {
            "repo": REPO,
            "release_id": 42,
            "tag": TAG,
            "source_commit": SHA,
            "approved_dir": approved,
            "manifest_path": pinned,
            "manifest_sha256": pinned_sha,
            "execute_uploads": True,
        }
    ]
    assert owner_checks == [
        {
            "repo": REPO,
            "release_id": 42,
            "tag": TAG,
            "source_commit": SHA,
            "owner_run_id": 1287,
            "owner_run_attempt": 1,
            "owner_head_sha": SHA,
        }
    ]
    assert json.loads(capsys.readouterr().out)["readyForFinalInventoryCheck"]


def test_github_cli_upload_never_clobbers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    commands: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> SimpleNamespace:
        commands.append(args)
        payload = b'{"id":101,"name":"A.whl","state":"uploaded"}'
        return SimpleNamespace(args=args, returncode=0, stdout=payload, stderr=b"")

    monkeypatch.setattr("scripts.stage_draft_release_assets.subprocess.run", fake_run)
    monkeypatch.setattr("scripts.stage_draft_release_assets.shutil.which", lambda _: "/usr/bin/gh")
    client = GitHubCLI()
    assert client.upload_asset(REPO, 42, tmp_path / "A.whl") == 101
    assert len(commands) == 1
    assert commands[0][:3] == [str(Path("/usr/bin/gh").resolve()), "api", "-X"]
    assert commands[0][-1] == (
        f"https://uploads.github.com/repos/{REPO}/releases/42/assets?name=A.whl"
    )
    assert "--clobber" not in commands[0]
    assert "--input" in commands[0]


@pytest.mark.parametrize("kind", ["commit", "tag", "blob", "malformed"])
def test_tag_dereference(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    client = GitHubCLI()

    def api(route: str) -> dict[str, Any]:
        if "/git/ref/tags/" in route:
            return {"object": {"type": kind, "sha": SHA}}
        if "/git/tags/" in route:
            return {"object": {"type": "commit", "sha": SHA}}
        raise AssertionError(route)

    monkeypatch.setattr(client, "_json", api)
    if kind in {"commit", "tag"}:
        assert client.tag_commit(REPO, TAG) == SHA
    else:
        with pytest.raises(ValueError, match="tag|commit"):
            client.tag_commit(REPO, TAG)


def test_cli_json_parsing_and_api_route(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import stage_draft_release_assets as module

    commands: list[list[str]] = []

    def fake_run(arguments: list[str]) -> bytes:
        commands.append(arguments)
        return b'{"id":42}'

    monkeypatch.setattr(module.GitHubCLI, "_run", staticmethod(fake_run))
    assert GitHubCLI().release(REPO, 42) == {"id": 42}
    assert commands == [["api", f"repos/{REPO}/releases/42"]]


@pytest.mark.parametrize("content", [b"null", b"[]", b"false", b"12"])
def test_non_object_api_response_fails(monkeypatch: pytest.MonkeyPatch, content: bytes) -> None:
    from scripts import stage_draft_release_assets as module

    monkeypatch.setattr(module.GitHubCLI, "_run", staticmethod(lambda _: content))
    client = GitHubCLI()
    with pytest.raises(ValueError, match="JSON object"):
        client.release(REPO, 42)


def test_cli_failed_exit_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:

    def broken(args: list[str], **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(args=args, returncode=1, stdout=b"", stderr=b"failed")

    monkeypatch.setattr("scripts.stage_draft_release_assets.subprocess.run", broken)
    monkeypatch.setattr("scripts.stage_draft_release_assets.shutil.which", lambda _: "/usr/bin/gh")
    client = GitHubCLI()
    with pytest.raises(ValueError, match="exit 1"):
        client.release(REPO, 42)


def test_missing_github_cli_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:

    monkeypatch.setattr("scripts.stage_draft_release_assets.shutil.which", lambda _: None)
    client = GitHubCLI()
    with pytest.raises(ValueError, match="not installed"):
        client.release(REPO, 42)


def test_asset_download_streams_to_new_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    commands: list[list[str]] = []

    def fake_run(args: list[str], **kwargs: object) -> SimpleNamespace:
        commands.append(args)
        output = cast(BinaryIO, kwargs["stdout"])
        output.write(b"approved bytes")
        return SimpleNamespace(args=args, returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr("scripts.stage_draft_release_assets.subprocess.run", fake_run)
    monkeypatch.setattr("scripts.stage_draft_release_assets.shutil.which", lambda _: "/usr/bin/gh")
    target = tmp_path / "download.bin"
    GitHubCLI().download_asset(REPO, 101, target)
    assert target.read_bytes() == b"approved bytes"
    assert commands[0][-1] == f"repos/{REPO}/releases/assets/101"
    assert "--clobber" not in commands[0]
    existing_client = GitHubCLI()
    with pytest.raises(FileExistsError):
        existing_client.download_asset(REPO, 101, target)


def test_download_error_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    def fake_run(args: list[str], **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(args=args, returncode=2, stdout=b"", stderr=b"")

    monkeypatch.setattr("scripts.stage_draft_release_assets.subprocess.run", fake_run)
    monkeypatch.setattr("scripts.stage_draft_release_assets.shutil.which", lambda _: "/usr/bin/gh")
    missing_path = tmp_path / "missing.bin"
    client = GitHubCLI()
    with pytest.raises(ValueError, match="download failed"):
        client.download_asset(REPO, 101, missing_path)


def test_broken_tag_ref_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import stage_draft_release_assets as module

    monkeypatch.setattr(module.GitHubCLI, "_json", lambda _, route: {"object": None})
    client = GitHubCLI()
    with pytest.raises(ValueError, match="invalid protected tag reference"):
        client.tag_commit(REPO, TAG)


def test_recursive_tag_loop_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import stage_draft_release_assets as module

    monkeypatch.setattr(
        module.GitHubCLI, "_json", lambda _, route: {"object": {"sha": SHA, "type": "tag"}}
    )
    client = GitHubCLI()
    with pytest.raises(ValueError, match="maximum depth"):
        client.tag_commit(REPO, TAG)


def test_upload_failure_is_not_retried_automatically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, args = _case(tmp_path)
    client.stop_upload = True
    with pytest.raises(ValueError, match="transport"):
        stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert client.upload_calls == ["A.whl"]


@pytest.mark.parametrize(
    "response",
    [
        b"null",
        b"[]",
        b'{"id":0,"name":"A.whl","state":"uploaded"}',
        b'{"id":true,"name":"A.whl","state":"uploaded"}',
        b'{"id":101,"name":"other.whl","state":"uploaded"}',
        b'{"id":101,"name":"A.whl","state":"starter"}',
    ],
)
def test_api_upload_requires_valid_ack(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, response: bytes
) -> None:
    from scripts import stage_draft_release_assets as module

    monkeypatch.setattr(module.GitHubCLI, "_run", staticmethod(lambda _: response))
    path = tmp_path / "A.whl"
    client = GitHubCLI()
    with pytest.raises(ValueError, match="did not confirm"):
        client.upload_asset(REPO, 42, path)


def test_api_asset_name_is_url_encoded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from scripts import stage_draft_release_assets as module

    arguments: list[list[str]] = []

    def fake_run(args: list[str]) -> bytes:
        arguments.append(args)
        return b'{"id":10,"name":"my asset #1.whl","state":"uploaded"}'

    monkeypatch.setattr(module.GitHubCLI, "_run", staticmethod(fake_run))
    path = tmp_path / "my asset #1.whl"
    GitHubCLI().upload_asset(REPO, 42, path)
    assert arguments[0][-1].endswith("/releases/42/assets?name=my%20asset%20%231.whl")


def test_writes_require_a_trusted_owner_gate_before_any_api_read(tmp_path: Path) -> None:
    client, args = _case(tmp_path)
    with pytest.raises(ValueError, match="owner"):
        stage(client, **args, execute_uploads=True)
    assert client.release_calls == 0
    assert client.upload_calls == []


def test_owner_approval_is_revalidated_before_every_asset_upload(tmp_path: Path) -> None:
    client, args = _case(tmp_path)
    checks = 0

    def owner_gate() -> None:
        nonlocal checks
        checks += 1
        if checks == 3:
            raise ValueError("owner run no longer active")

    with pytest.raises(ValueError, match="owner run"):
        stage(client, **args, execute_uploads=True, owner_gate=owner_gate)
    assert client.upload_calls == ["A.whl"]
    assert client.remote == {"A.whl": client.files["A.whl"]}
    assert not client.published


@pytest.mark.parametrize(
    ("variable", "spoofed"),
    [
        ("GITHUB_ACTIONS", "false"),
        ("GITHUB_REPOSITORY", "other/repo"),
        ("GITHUB_WORKFLOW_REF", f"{REPO}/.github/workflows/ci.yml@refs/heads/main"),
        ("GITHUB_EVENT_NAME", "push"),
        ("GITHUB_RUN_ID", "999"),
        ("GITHUB_RUN_ATTEMPT", "2"),
        ("GITHUB_SHA", "b" * 40),
        ("GITHUB_REF", "refs/heads/feature"),
    ],
)
def test_cli_owner_context_drift_refuses_before_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str, spoofed: str
) -> None:
    from scripts import stage_draft_release_assets as module

    for key, value in {
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/publish-release.yml@refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_RUN_ID": "1287",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": SHA,
        "GITHUB_REF": "refs/heads/main",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv(variable, spoofed)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "stage_draft_release_assets",
            "--repo",
            REPO,
            "--release-id",
            "42",
            "--tag",
            TAG,
            "--source-commit",
            SHA,
            "--approved-assets",
            str(tmp_path / "approved"),
            "--manifest",
            str(tmp_path / "approved.json"),
            "--manifest-sha256",
            "a" * 64,
            "--execute-uploads",
            "--confirm-repository",
            REPO,
            "--confirm-release-id",
            "42",
            "--owner-run-id",
            "1287",
            "--owner-run-attempt",
            "1",
            "--owner-head-sha",
            SHA,
        ],
    )
    monkeypatch.setattr(
        module,
        "stage",
        lambda *_args, **_kwargs: pytest.fail("untrusted workflow reached staging"),
    )
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2


def test_owner_run_completion_after_upload_does_not_claim_success(tmp_path: Path) -> None:
    client, args = _case(tmp_path)
    checks = 0

    def owner_gate() -> None:
        nonlocal checks
        checks += 1
        if checks == 4:
            raise ValueError("owner run completed before final verification")

    with pytest.raises(ValueError, match="owner run completed"):
        stage(client, **args, execute_uploads=True, owner_gate=owner_gate)
    assert client.upload_calls == ["A.whl", "B.tar.gz"]
    assert client.remote == client.files
    assert client.published is False


def test_completed_staging_does_not_claim_exclusive_lock_or_publish_authority(
    tmp_path: Path,
) -> None:
    client, args = _case(tmp_path)
    read_only = stage(client, **args)
    assert read_only["publicationAuthorized"] is False
    assert read_only["exclusiveWriterVerified"] is False
    complete = stage(client, **args, execute_uploads=True, owner_gate=lambda: None)
    assert complete["readyForFinalInventoryCheck"] is True
    assert complete["publicationAuthorized"] is False
    assert complete["exclusiveWriterVerified"] is False


def test_cli_refuses_incomplete_pinned_family_before_any_remote_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts import stage_draft_release_assets as module

    client, args = _case(tmp_path)
    # This deliberately valid SHA-pinned manifest only has A.whl/B.tar.gz;
    # a real server release needs all independently reviewed family roles.
    context = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_WORKFLOW_REF": f"{REPO}/.github/workflows/publish-release.yml@refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_RUN_ID": "1287",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_SHA": SHA,
        "GITHUB_REF": "refs/heads/main",
    }
    for key, value in context.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(
        module,
        "_owner_upload_context",
        lambda _args: (client, lambda: None),
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "stage_draft_release_assets",
            "--repo",
            REPO,
            "--release-id",
            "42",
            "--tag",
            TAG,
            "--source-commit",
            SHA,
            "--approved-assets",
            str(args["approved_dir"]),
            "--manifest",
            str(args["manifest_path"]),
            "--manifest-sha256",
            args["manifest_sha256"],
            "--execute-uploads",
            "--confirm-repository",
            REPO,
            "--confirm-release-id",
            "42",
            "--owner-run-id",
            "1287",
            "--owner-run-attempt",
            "1",
            "--owner-head-sha",
            SHA,
        ],
    )
    with pytest.raises(SystemExit) as result:
        module.main()
    assert result.value.code == 2
    assert client.release_calls == 0
    assert client.upload_calls == []
