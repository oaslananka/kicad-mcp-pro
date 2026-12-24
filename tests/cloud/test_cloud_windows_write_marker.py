"""Real Win32 atomically exclusive local Cloud-write proof replay tests.

These tests create only disposable marker files under pytest tmp_path and
never start KiCad, connect Cloud, or invoke a native PCB mutation.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from kicad_mcp.cloud_windows_write_marker import default_windows_write_marker_directory
from kicad_mcp.cloud_write_marker import LocalWriteMarker

WINDOWS = pytest.mark.skipif(os.name != "nt", reason="requires native Windows CreateFileW")
SESSION = "33333333-3333-4333-8333-333333333333"
REQUEST = "44444444-4444-4444-8444-444444444444"


def _approved_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    directory = tmp_path / "KiCadMCPPro" / "Cloud" / "write-markers"
    directory.mkdir(parents=True)
    assert default_windows_write_marker_directory() == directory
    return directory


@WINDOWS
def test_windows_marker_survives_restarts_and_blocks_replay(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    directory = _approved_directory(monkeypatch, tmp_path)
    store = LocalWriteMarker(directory)
    assert store.consume_once(SESSION, REQUEST) is True
    assert LocalWriteMarker(directory).consume_once(SESSION, REQUEST) is False
    assert (
        LocalWriteMarker(directory).consume_once("55555555-5555-4555-8555-555555555555", REQUEST)
        is False
    )
    path = directory / (REQUEST + ".used")
    assert path.read_bytes() == (SESSION + "\n").encode("ascii")
    assert len(list(directory.iterdir())) == 1


@WINDOWS
def test_windows_marker_concurrent_claim_has_only_one_winner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    directory = _approved_directory(monkeypatch, tmp_path)
    with ThreadPoolExecutor(max_workers=12) as executor:
        results = list(
            executor.map(
                lambda _: LocalWriteMarker(directory).consume_once(SESSION, REQUEST), range(36)
            )
        )
    assert results.count(True) == 1
    assert results.count(False) == 35
    assert len(list(directory.iterdir())) == 1


@WINDOWS
def test_windows_marker_rejects_untrusted_path_and_missing_private_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    expected = default_windows_write_marker_directory()
    assert expected is not None
    assert LocalWriteMarker(expected).consume_once(SESSION, REQUEST) is False
    outsider = tmp_path / "attacker-picked"
    outsider.mkdir()
    assert LocalWriteMarker(outsider).consume_once(SESSION, REQUEST) is False
    assert not (outsider / (REQUEST + ".used")).exists()
    assert not expected.exists()


@WINDOWS
def test_windows_marker_fsync_failure_is_denied_and_non_replayable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    directory = _approved_directory(monkeypatch, tmp_path)
    original = os.fsync

    def fail(_: int) -> None:
        raise OSError("simulated disk flush failure")

    monkeypatch.setattr(os, "fsync", fail)
    assert LocalWriteMarker(directory).consume_once(SESSION, REQUEST) is False
    monkeypatch.setattr(os, "fsync", original)
    assert LocalWriteMarker(directory).consume_once(SESSION, REQUEST) is False
    assert (directory / (REQUEST + ".used")).exists()


@WINDOWS
def test_windows_existing_marker_cannot_be_overwritten(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    directory = _approved_directory(monkeypatch, tmp_path)
    target = directory / (REQUEST + ".used")
    target.write_bytes(b"OTHER_SESSION_KEEP_PRIVATE")
    assert LocalWriteMarker(directory).consume_once(SESSION, REQUEST) is False
    assert target.read_bytes() == b"OTHER_SESSION_KEEP_PRIVATE"


@WINDOWS
def test_windows_symlinked_marker_directory_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    approved = _approved_directory(monkeypatch, tmp_path)
    alternate = tmp_path / "untrusted"
    alternate.mkdir()
    approved.rmdir()
    try:
        approved.symlink_to(alternate, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Windows local policy prohibits creating a symlink")
    assert LocalWriteMarker(approved).consume_once(SESSION, REQUEST) is False
    assert not (alternate / (REQUEST + ".used")).exists()


@WINDOWS
def test_windows_missing_user_application_data_is_denied(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert default_windows_write_marker_directory() is None
    assert LocalWriteMarker(tmp_path).consume_once(SESSION, REQUEST) is False


@WINDOWS
def test_windows_short_marker_write_consumes_request_without_success(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    directory = _approved_directory(monkeypatch, tmp_path)
    original_write = os.write
    monkeypatch.setattr(os, "write", lambda _fd, payload: len(payload) - 1)
    assert LocalWriteMarker(directory).consume_once(SESSION, REQUEST) is False
    monkeypatch.setattr(os, "write", original_write)
    assert LocalWriteMarker(directory).consume_once(SESSION, REQUEST) is False


@WINDOWS
def test_windows_marker_handle_conversion_failure_denies_replay(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import msvcrt

    directory = _approved_directory(monkeypatch, tmp_path)

    def denied(_handle: int, _flags: int) -> int:
        raise OSError("simulated CRT failure")

    monkeypatch.setattr(msvcrt, "open_osfhandle", denied)
    assert LocalWriteMarker(directory).consume_once(SESSION, REQUEST) is False
    assert (directory / (REQUEST + ".used")).is_file()


@pytest.mark.skipif(os.name == "nt", reason="POSIX-only negative import contract")
def test_windows_marker_default_does_not_select_posix_path() -> None:
    assert default_windows_write_marker_directory() is None


@WINDOWS
def test_owner_can_prepare_private_replay_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kicad_mcp.cloud_windows_write_marker import prepare_owner_windows_write_marker_directory
    from kicad_mcp.cloud_write_marker import LocalWriteMarker

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    parent = tmp_path / "KiCadMCPPro" / "Cloud"
    parent.mkdir(parents=True)
    marker_dir = parent / "write-markers"
    assert not marker_dir.exists()
    assert prepare_owner_windows_write_marker_directory() == marker_dir
    assert marker_dir.is_dir()
    assert prepare_owner_windows_write_marker_directory() == marker_dir
    assert LocalWriteMarker(marker_dir).consume_once(SESSION, REQUEST) is True
    assert LocalWriteMarker(marker_dir).consume_once(SESSION, REQUEST) is False


@WINDOWS
def test_owner_marker_prepare_provisions_a_fresh_windows_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A newly paired computer has no application folder yet."""
    from kicad_mcp.cloud_windows_write_marker import prepare_owner_windows_write_marker_directory

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    marker_dir = tmp_path / "KiCadMCPPro" / "Cloud" / "write-markers"
    assert prepare_owner_windows_write_marker_directory() == marker_dir
    assert marker_dir.is_dir()


@WINDOWS
@pytest.mark.parametrize("redirected", ["KiCadMCPPro", "KiCadMCPPro/Cloud"])
def test_owner_marker_prepare_rejects_a_redirected_ancestor(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, redirected: str
) -> None:
    import _winapi

    from kicad_mcp.cloud_windows_write_marker import prepare_owner_windows_write_marker_directory
    from kicad_mcp.cloud_write_contract import LocalWriteDeniedError

    profile = tmp_path / "profile"
    outsider = tmp_path / "other"
    profile.mkdir()
    outsider.mkdir()
    link = profile / redirected
    link.parent.mkdir(exist_ok=True)
    # A junction needs no special privilege, unlike a symbolic link.
    _winapi.CreateJunction(str(outsider), str(link))
    monkeypatch.setenv("LOCALAPPDATA", str(profile))
    with pytest.raises(LocalWriteDeniedError):
        prepare_owner_windows_write_marker_directory()
    assert list(outsider.iterdir()) == []


@WINDOWS
def test_owner_marker_prepare_requires_the_local_appdata_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kicad_mcp.cloud_windows_write_marker import prepare_owner_windows_write_marker_directory
    from kicad_mcp.cloud_write_contract import LocalWriteDeniedError

    missing = tmp_path / "missing"
    monkeypatch.setenv("LOCALAPPDATA", str(missing))
    with pytest.raises(LocalWriteDeniedError):
        prepare_owner_windows_write_marker_directory()
    assert not missing.exists()


@WINDOWS
def test_owner_marker_prepare_rejects_reparse_destination(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kicad_mcp.cloud_windows_write_marker import prepare_owner_windows_write_marker_directory
    from kicad_mcp.cloud_write_contract import LocalWriteDeniedError

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    parent = tmp_path / "KiCadMCPPro" / "Cloud"
    parent.mkdir(parents=True)
    outsider = tmp_path / "other"
    outsider.mkdir()
    try:
        (parent / "write-markers").symlink_to(outsider, target_is_directory=True)
    except OSError:
        pytest.skip("Windows developer mode/symlink privilege unavailable")
    with pytest.raises(LocalWriteDeniedError):
        prepare_owner_windows_write_marker_directory()
    assert list(outsider.iterdir()) == []


@WINDOWS
def test_owner_marker_prepare_denies_unavailable_local_appdata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kicad_mcp.cloud_windows_write_marker import prepare_owner_windows_write_marker_directory
    from kicad_mcp.cloud_write_contract import LocalWriteDeniedError

    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    with pytest.raises(LocalWriteDeniedError):
        prepare_owner_windows_write_marker_directory()
