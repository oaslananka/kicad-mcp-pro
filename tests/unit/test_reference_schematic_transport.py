"""Reviewed external stdio transport is restricted to an isolated schematic session."""

from pathlib import Path

import pytest

from scripts import serve_reference_schematic as transport


def test_transport_command_uses_private_stdin_server(tmp_path: Path) -> None:
    command = transport.transport_command(
        tmp_path / "source",
        tmp_path / "runtime",
        tmp_path / "scratch",
        tmp_path / "temp",
        "attempt-004",
    )
    assert command[-3:] == ["/repo/.venv/bin/python", "-m", "scripts.serve_reference_schematic"]
    assert command.count("--bind") == 1
    assert "--unshare-all" in command and "--clearenv" in command
    assert "--share-net" not in command
    assert command[command.index("KICAD_REFERENCE_SCHEMATIC_SESSION") + 1] == "attempt-004"


@pytest.mark.parametrize("value", ["", "../attempt-004", "attempt-001;foo", "attempt-000"])
def test_invalid_attempt_identity_rejected(value: str) -> None:
    with pytest.raises(ValueError):
        transport.validate_attempt_id(value)


def test_transport_reservation_is_exclusive(tmp_path: Path) -> None:
    transport.reserve_transport(tmp_path, "attempt-004")
    with pytest.raises(FileExistsError):
        transport.reserve_transport(tmp_path, "attempt-004")


def test_child_rejects_host_before_server_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transport.native, "_private_mounts", lambda: False)
    with pytest.raises(ValueError, match="private"):
        transport.serve_child("attempt-004")


def test_existing_reference_tree_is_masked(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / ".dev-tools").mkdir()
    command = transport.transport_command(
        source, tmp_path / "runtime", tmp_path / "scratch", tmp_path / "temp", "attempt-004"
    )
    index = command.index("/repo/.dev-tools")
    assert command[index - 1 : index + 3] == [
        "--tmpfs",
        "/repo/.dev-tools",
        "--remount-ro",
        "/repo/.dev-tools",
    ]


@pytest.mark.skipif(transport.sys.platform != "linux", reason="Linux owner and mode contract")
def test_reservation_requires_exact_unused_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.evals.reference_agent_runner import ReferenceAgentWorkspace

    source = tmp_path / "source"
    board = source / "docs/evidence/reference-boards/stm32f072-usbc/v1"
    board.mkdir(parents=True)
    (board / "original-prompt.md").write_text("fixture", encoding="utf-8")
    monkeypatch.setattr(transport, "_reviewed_inputs", lambda *_: ({"prompt": "a" * 64}, set()))
    workspace = ReferenceAgentWorkspace.for_reviewed_attempt(
        checkout_dir=source, board_id="stm32f072-usbc", attempt_number=4
    )
    transport.prepare_reserved_attempt(workspace, "a" * 40)
    transport._validate_reservation(workspace, "a" * 40)
    with pytest.raises(ValueError, match="identity"):
        transport._validate_reservation(workspace, "b" * 40)
    with pytest.raises(FileExistsError):
        transport.prepare_reserved_attempt(workspace, "a" * 40)
    transport.reserve_transport(workspace.scratch_dir, workspace.attempt_id)
    with pytest.raises(ValueError, match="unused"):
        transport._validate_reservation(workspace, "a" * 40)


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_reservation_rejects_unsupported_platform_before_uid_lookup(
    monkeypatch: pytest.MonkeyPatch, platform: str
) -> None:
    monkeypatch.setattr(transport.sys, "platform", platform)
    monkeypatch.delattr(transport.os, "getuid", raising=False)
    with pytest.raises(ValueError, match="Linux"):
        transport._validate_reservation(None, "a" * 40)
