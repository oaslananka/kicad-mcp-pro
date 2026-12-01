"""Exercise the owner consumption path without any remote mutations."""

from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from scripts import inspect_owner_server_bundle as owner
from tests.unit.test_draft_producer_archive import FakeClient
from tests.unit.test_prepare_owner_server_assets import (
    RUN,
    SOURCE,
    TAG,
    SignedSubjects,
    fixture,
    prepare,
)
from tests.unit.test_stage_draft_release_assets import FakeGitHub


def _case(tmp_path: Path) -> tuple:
    client, archives = fixture(tmp_path)
    result = prepare(tmp_path, client, archives, SignedSubjects())
    bundle = tmp_path / "approved"
    (bundle / "preparation-report.json").write_text(json.dumps(result))
    archive = tmp_path / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as out:
        for path in bundle.rglob("*"):
            if path.is_file():
                out.write(path, path.relative_to(bundle).as_posix())
    api = FakeClient()
    api.run["path"] = ".github/workflows/draft-producer-preflight.yml"
    api.art["name"] = "owner-server-preparation"
    pin = hashlib.sha256(archive.read_bytes()).hexdigest()
    api.art["digest"] = "sha256:" + pin
    api.art["size_in_bytes"] = archive.stat().st_size
    files = {p.name: p.read_bytes() for p in (bundle / "assets").iterdir()}
    draft = FakeGitHub(files, existing=(sorted(files)[0],), tag=TAG)
    kwargs = dict(
        tag=TAG,
        source_sha=SOURCE,
        run_id=RUN,
        run_attempt=1,
        artifact_id=api.art["id"],
        archive_sha256=pin,
        manifest_sha256=result["manifestSha256"],
        downloaded_zip=archive,
        release_id=42,
    )
    return api, draft, kwargs


def test_owner_reverifies_bundle_and_plans_only_missing(tmp_path: Path) -> None:
    api, draft, kwargs = _case(tmp_path)
    verifier = SignedSubjects()
    result = owner.inspect_bundle(api, draft, verifier, **kwargs)
    assert len(result["preserveExisting"]) == 1
    assert len(result["uploadMissingOnly"]) == 10
    assert len(verifier.calls) == 4
    assert result["mode"] == "read-only"
    assert result["publicationAuthorized"] is False
    assert not draft.upload_calls


@pytest.mark.parametrize(
    "field,value",
    [
        ("archive_sha256", "0" * 64),
        ("manifest_sha256", "0" * 64),
        ("run_attempt", 2),
        ("source_sha", "b" * 40),
    ],
)
def test_owner_rejects_unbound_inputs_before_draft_reads(tmp_path: Path, field, value) -> None:
    api, draft, kwargs = _case(tmp_path)
    kwargs[field] = value
    with pytest.raises(ValueError):
        owner.inspect_bundle(api, draft, SignedSubjects(), **kwargs)
    assert draft.release_calls == 0
    assert not draft.upload_calls


def test_published_target_is_never_modified(tmp_path: Path) -> None:
    api, draft, kwargs = _case(tmp_path)
    draft.published = True
    with pytest.raises(ValueError, match="draft"):
        owner.inspect_bundle(api, draft, SignedSubjects(), **kwargs)
    assert not draft.upload_calls


def test_wrong_signature_stops_before_draft_reads(tmp_path: Path) -> None:
    api, draft, kwargs = _case(tmp_path)
    with pytest.raises(ValueError, match="invocation"):
        owner.inspect_bundle(api, draft, SignedSubjects(wrong_attempt=True), **kwargs)
    assert draft.release_calls == 0
    assert not draft.upload_calls


@pytest.mark.parametrize("member", ["assets/../escape", "assets/extra.exe", "manifest.json"])
def test_unexpected_or_duplicate_archive_members_denied(tmp_path: Path, member: str) -> None:
    api, draft, kwargs = _case(tmp_path)
    archive = kwargs["downloaded_zip"]
    if member == "manifest.json":
        with (
            pytest.warns(UserWarning, match="Duplicate name"),
            zipfile.ZipFile(archive, "a") as out,
        ):
            out.writestr(member, b"unexpected")
    else:
        with zipfile.ZipFile(archive, "a") as out:
            out.writestr(member, b"unexpected")
    pin = hashlib.sha256(archive.read_bytes()).hexdigest()
    api.art["digest"] = "sha256:" + pin
    api.art["size_in_bytes"] = archive.stat().st_size
    kwargs["archive_sha256"] = pin
    with pytest.raises(ValueError, match="ZIP archive members"):
        owner.inspect_bundle(api, draft, SignedSubjects(), **kwargs)
    assert not draft.release_calls
    assert not draft.upload_calls


def test_artifact_metadata_drift_denied_before_draft_read(tmp_path: Path) -> None:
    api, draft, kwargs = _case(tmp_path)
    api.changed_after_first_artifact_read = True
    with pytest.raises(ValueError, match="metadata changed"):
        owner.inspect_bundle(api, draft, SignedSubjects(), **kwargs)
    assert not draft.release_calls


def test_invalid_cli_input_is_read_only_denial(tmp_path: Path, monkeypatch, capsys) -> None:
    import sys

    api, draft, kwargs = _case(tmp_path)
    monkeypatch.setattr(owner, "GitHubArtifactClient", lambda: api)
    monkeypatch.setattr(owner, "GitHubCLI", lambda: draft)
    monkeypatch.setattr(owner, "GitHubAttestationCLI", SignedSubjects)
    argv = ["inspect_owner_server_bundle"]
    for key, value in kwargs.items():
        argv.extend(("--" + key.replace("_", "-"), str(value)))
    monkeypatch.setattr(sys, "argv", argv)
    assert owner.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["publicationAuthorized"] is False
    argv[argv.index("--manifest-sha256") + 1] = "0" * 64
    assert owner.main() == 1
    assert not draft.upload_calls


def test_archive_bytes_changed_after_pin_denied(tmp_path: Path) -> None:
    api, draft, kwargs = _case(tmp_path)
    kwargs["downloaded_zip"].write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="archive SHA256 mismatch"):
        owner.inspect_bundle(api, draft, SignedSubjects(), **kwargs)
    assert not draft.release_calls


def test_invalid_release_id_denied_before_api(tmp_path: Path) -> None:
    api, draft, kwargs = _case(tmp_path)
    kwargs["release_id"] = 0
    with pytest.raises(ValueError, match="inspection identity"):
        owner.inspect_bundle(api, draft, SignedSubjects(), **kwargs)
    assert api.artifact_reads == 0


def test_corrupt_zip_with_matching_digest_still_denied(tmp_path: Path) -> None:
    api, draft, kwargs = _case(tmp_path)
    raw = b"not a valid ZIP"
    kwargs["downloaded_zip"].write_bytes(raw)
    pin = hashlib.sha256(raw).hexdigest()
    kwargs["archive_sha256"] = pin
    api.art["digest"] = "sha256:" + pin
    api.art["size_in_bytes"] = len(raw)
    with pytest.raises(ValueError, match="invalid preparation ZIP"):
        owner.inspect_bundle(api, draft, SignedSubjects(), **kwargs)
    assert not draft.release_calls


def _ready_configuration(tmp_path: Path, monkeypatch) -> None:
    from scripts.check_release_draft_cutover import _PUBLISHERS
    from tests.unit.test_release_draft_cutover import (
        _draft,
        _fixture,
        _ready_owner,
        _safe_release_please_owner,
        _wire_owner_callees,
    )

    root = _fixture(tmp_path / "configuration")
    _draft(root)
    _ready_owner(root)
    _safe_release_please_owner(root)
    for publisher in _PUBLISHERS:
        (root / ".github/workflows" / publisher).write_text("on:\n  workflow_call:\n")
    _wire_owner_callees(root)
    (root / ".github/actions-policy.json").write_text(json.dumps({"release_asset_mutations": []}))
    monkeypatch.setattr(owner, "REPO_ROOT", root)


def _stage_context(tmp_path: Path, monkeypatch) -> tuple:
    from tests.unit.test_draft_release_owner import FakeOwnerClient

    api, draft, kwargs = _case(tmp_path)
    _ready_configuration(tmp_path, monkeypatch)
    context = FakeOwnerClient()
    context.run_data["head_sha"] = SOURCE
    context.tag_sha = SOURCE
    context.release_data["tag_name"] = TAG

    class Writer(FakeGitHub):
        def workflow_run(self, repo: str, run_id: int) -> dict:
            return context.workflow_run(repo, run_id)

        def tag_ruleset(self, repo: str) -> dict:
            return context.tag_ruleset(repo)

        def upload_asset(self, repo: str, release_id: int, path: Path) -> None:
            super().upload_asset(repo, release_id, path)
            if context.run_data.get("stop_after_upload"):
                context.run_data["status"] = "completed"

    writer = Writer(draft.files, existing=tuple(draft.remote), tag=TAG)
    return api, writer, context, owner.BundlePins(**kwargs)


def test_current_published_first_mode_blocks_integrated_staging(tmp_path: Path) -> None:
    api, draft, kwargs = _case(tmp_path)
    with pytest.raises(ValueError, match="draft-first"):
        owner.stage_verified_bundle(
            api,
            draft,
            SignedSubjects(),
            pins=owner.BundlePins(**kwargs),
            owner_run_id=98765,
            owner_run_attempt=2,
        )
    assert not draft.release_calls and not draft.upload_calls


def test_integrated_staging_and_idempotent_retry(tmp_path: Path, monkeypatch) -> None:
    api, draft, context, pins = _stage_context(tmp_path, monkeypatch)
    result = owner.stage_verified_bundle(
        api, draft, SignedSubjects(), pins=pins, owner_run_id=98765, owner_run_attempt=2
    )
    assert result["readyForFinalInventoryCheck"] is True
    assert result["publicationAuthorized"] is False
    assert len(draft.upload_calls) == 10
    assert context.calls.count("run") >= 10
    owner.stage_verified_bundle(
        api, draft, SignedSubjects(), pins=pins, owner_run_id=98765, owner_run_attempt=2
    )
    assert len(draft.upload_calls) == 10


def test_integrated_staging_stops_when_owner_completes(tmp_path: Path, monkeypatch) -> None:
    api, draft, context, pins = _stage_context(tmp_path, monkeypatch)
    context.run_data["stop_after_upload"] = True
    with pytest.raises(ValueError, match="active main owner"):
        owner.stage_verified_bundle(
            api, draft, SignedSubjects(), pins=pins, owner_run_id=98765, owner_run_attempt=2
        )
    assert len(draft.upload_calls) == 1
    assert len(draft.remote) == 2
    context.run_data["status"] = "in_progress"
    context.run_data["stop_after_upload"] = False
    result = owner.stage_verified_bundle(
        api, draft, SignedSubjects(), pins=pins, owner_run_id=98765, owner_run_attempt=2
    )
    assert len(draft.upload_calls) == 10
    assert result["readyForFinalInventoryCheck"] is True
