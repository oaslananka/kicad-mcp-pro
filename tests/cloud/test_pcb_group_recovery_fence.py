"""The next Connector process must not forget an unconfirmed native group."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from kicad_mcp.cloud_pcb_group_recovery import PcbGroupRecoveryError, PcbGroupRecoveryFence
from kicad_mcp.cloud_readonly_boundary import OperatorProject

DEVICE = "11111111-1111-4111-8111-111111111111"
PROJECT = "22222222-2222-4222-8222-222222222222"


def fixture(tmp_path: Path) -> tuple[Path, OperatorProject]:
    root = tmp_path / "state"
    root.mkdir(mode=0o700)
    board = tmp_path / "board"
    board.mkdir()
    return root, OperatorProject(DEVICE, PROJECT, board, "demo")


def test_pending_survives_new_instance_and_project_alias(tmp_path: Path) -> None:
    root, project = fixture(tmp_path)
    fence = PcbGroupRecoveryFence(root)
    with fence.hold(project) as held:
        held.start_group()
    alias = replace(project, project_id="33333333-3333-4333-8333-333333333333")
    restarted = PcbGroupRecoveryFence(root)
    assert restarted.pending(alias)
    with pytest.raises(PcbGroupRecoveryError), restarted.hold(alias):
        pytest.fail("unconfirmed group admitted a subsequent mutation")
    # Other boards are not locked by an unrelated failure.
    with restarted.hold(replace(project, filename_stem="other")):
        pass


def test_verified_group_releases_marker_and_serializes_writers(tmp_path: Path) -> None:
    root, project = fixture(tmp_path)
    fence = PcbGroupRecoveryFence(root)
    with fence.hold(project) as held:
        held.start_group()
        assert fence.pending(project)
        with pytest.raises(PcbGroupRecoveryError), PcbGroupRecoveryFence(root).hold(project):
            pytest.fail("concurrent writer was admitted")
        held.finish_verified_group()
    assert not PcbGroupRecoveryFence(root).pending(project)
    with fence.hold(project):
        pass


@pytest.mark.skipif(os.name != "posix", reason="POSIX crash test; Win32 requires native acceptance")
def test_process_exit_after_begin_preserves_pending_marker(tmp_path: Path) -> None:
    root, project = fixture(tmp_path)
    source = """
import os, sys
from pathlib import Path
from kicad_mcp.cloud_pcb_group_recovery import PcbGroupRecoveryFence
from kicad_mcp.cloud_readonly_boundary import OperatorProject
root, board = map(Path, sys.argv[1:])
project = OperatorProject('device', 'project', board, 'demo')
with PcbGroupRecoveryFence(root).hold(project) as held:
    held.start_group()
    os._exit(23)
"""
    result = subprocess.run(
        [sys.executable, "-c", source, str(root), str(project.directory)],
        check=False,
        timeout=15,
    )
    assert result.returncode == 23
    assert PcbGroupRecoveryFence(root).pending(project)
    with pytest.raises(PcbGroupRecoveryError), PcbGroupRecoveryFence(root).hold(project):
        pytest.fail("crash state forgotten")


@pytest.mark.skipif(os.name != "posix", reason="POSIX private-directory security test")
def test_untrusted_marker_is_never_followed_or_cleared(tmp_path: Path) -> None:
    root, project = fixture(tmp_path)
    fence = PcbGroupRecoveryFence(root)
    with fence.hold(project) as held:
        held.start_group()
    pending = next(root.glob("*.pending"))
    pending.unlink()
    outside = tmp_path / "outside.txt"
    outside.write_text("untouched")
    pending.symlink_to(outside)
    assert fence.pending(project)
    with pytest.raises(PcbGroupRecoveryError), fence.hold(project):
        pytest.fail("symlink permitted write")
    assert outside.read_text() == "untouched"


def test_reconcile_only_fresh_same_endpoint_new_instance(tmp_path: Path) -> None:
    root, project = fixture(tmp_path)
    fence = PcbGroupRecoveryFence(root)
    endpoint, old, new = "a" * 64, "b" * 64, "c" * 64
    with fence.hold(project) as held:
        held.start_group((endpoint, old))
        assert not fence.reconcile_restarted_editor(project, lambda: (endpoint, new))
    assert not fence.reconcile_restarted_editor(project, lambda: (endpoint, old))
    assert not fence.reconcile_restarted_editor(project, lambda: ("d" * 64, new))
    assert not fence.reconcile_restarted_editor(project, lambda: (endpoint, "bad"))

    def under_lock() -> tuple[str, str]:
        with pytest.raises(PcbGroupRecoveryError), fence.hold(project):
            pytest.fail("concurrent write admitted during reconciliation")
        return endpoint, new

    assert fence.reconcile_restarted_editor(project, under_lock)
    assert not fence.pending(project)
    assert not fence.reconcile_restarted_editor(project, lambda: (endpoint, new))


def test_legacy_or_corrupt_marker_cannot_be_reconciled(tmp_path: Path) -> None:
    root, project = fixture(tmp_path)
    fence = PcbGroupRecoveryFence(root)
    with fence.hold(project) as held:
        held.start_group()
    assert not fence.reconcile_restarted_editor(project, lambda: ("a" * 64, "b" * 64))
    assert fence.pending(project)


def test_marker_is_not_cleared_by_invalid_or_expired_holder(tmp_path) -> None:
    root, project = fixture(tmp_path)
    fence = PcbGroupRecoveryFence(root)
    with fence.hold(project) as held:
        with pytest.raises(PcbGroupRecoveryError):
            held.finish_verified_group()
        with pytest.raises(PcbGroupRecoveryError):
            held.start_group(("bad", "identity"))
        held.start_group(("a" * 64, "b" * 64))
        with pytest.raises(PcbGroupRecoveryError):
            held.start_group()
    with pytest.raises(PcbGroupRecoveryError):
        held.finish_verified_group()
    assert fence.pending(project)
    assert not fence.reconcile_restarted_editor(project, lambda: ("a" * 64, "b" * 64))


def test_fence_rejects_nonproject_paths_and_malformed_records(tmp_path) -> None:
    root, project = fixture(tmp_path)
    fence = PcbGroupRecoveryFence(root)
    for wrong in (
        replace(project, filename_stem="../escape"),
        replace(project, directory=root / "missing"),
    ):
        with pytest.raises(PcbGroupRecoveryError):
            fence.pending(wrong)
    with fence.hold(project) as held:
        held.start_group(("a" * 64, "b" * 64))
        marker = next(root.glob("*.pending"))
        marker.write_bytes(b"x" * 162)
        with pytest.raises(PcbGroupRecoveryError):
            held.finish_verified_group()
    assert not fence.reconcile_restarted_editor(project, lambda: ("a" * 64, "c" * 64))
    assert fence.pending(project)
