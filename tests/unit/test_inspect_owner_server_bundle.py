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
