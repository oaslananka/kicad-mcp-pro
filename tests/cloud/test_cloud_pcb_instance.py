"""Local-only native instance proof and trusted child pinning."""

from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from kicad_mcp import cloud_pcb_instance as subject
from kicad_mcp.cloud_readonly_boundary import OperatorProject
from kicad_mcp.project.stdio_worker import project_worker_parameters


def test_exact_native_board_probe_and_child_pinning(tmp_path: Path, monkeypatch) -> None:
    project = OperatorProject("device", "project", tmp_path, "demo")
    board = SimpleNamespace(
        name="demo.kicad_pcb",
        get_project=lambda: SimpleNamespace(path=str(tmp_path)),
        get_as_string=lambda: "(kicad_pcb)",
    )
    reads: list[str] = []
    transport = SimpleNamespace(_kicad_token=uuid4().hex, _socket_path="ipc://fixture")
    client = SimpleNamespace(
        _client=transport,
        get_version=lambda: reads.append("version"),
        get_board=lambda: board,
        close=lambda: reads.append("close"),
    )
    monkeypatch.setattr(subject, "KiCad", lambda **_: client)
    monkeypatch.setattr(
        "kicad_mcp.config.get_config",
        lambda: SimpleNamespace(
            kicad_socket_path=None,
            kicad_token=None,
        ),
    )
    identity = subject.probe_native_pcb_instance(project)
    assert reads == ["version", "version", "close"]
    assert identity.token not in repr(identity)
    assert all(len(value) == 64 for value in identity.fingerprint)
    params = project_worker_parameters(
        tmp_path, profile="expert", operating_mode="write", native_instance=identity
    )
    assert params.env is not None
    assert params.env["KICAD_MCP_KICAD_TOKEN"] == params.env["KICAD_API_TOKEN"] == identity.token
    assert (
        params.env["KICAD_MCP_KICAD_SOCKET_PATH"]
        == params.env["KICAD_API_SOCKET"]
        == identity.endpoint
    )
    assert identity.token not in str(params.args)
    with pytest.raises(ValueError):
        project_worker_parameters(tmp_path, native_instance=identity)
    board.name = "wrong.kicad_pcb"
    with pytest.raises(ValueError):
        subject.probe_native_pcb_instance(project)
    board.name = "demo.kicad_pcb"
    for invalid_identity in (None, "", 123, "x" * 1025):
        transport._kicad_token = invalid_identity
        with pytest.raises(ValueError):
            subject.probe_native_pcb_instance(project)
    del transport._kicad_token
    with pytest.raises(ValueError):
        subject.probe_native_pcb_instance(project)


def test_native_worker_binds_owner_files_over_inherited_paths(tmp_path, monkeypatch) -> None:
    root = tmp_path / "selected"
    root.mkdir()
    project = root / "demo.kicad_pro"
    pcb = root / "demo.kicad_pcb"
    for path in (project, pcb):
        path.write_text("fixture")
    identity = subject.NativePcbInstance("ipc://fixture", uuid4().hex)
    for key in ("PROJECT_FILE", "PCB_FILE", "SCH_FILE", "OUTPUT_DIR"):
        monkeypatch.setenv("KICAD_MCP_" + key, str(tmp_path / "other"))
    params = project_worker_parameters(
        root,
        profile="expert",
        operating_mode="write",
        native_instance=identity,
        owner_project_file=project,
    )
    assert params.env["KICAD_MCP_PROJECT_FILE"] == str(project.resolve())
    assert params.env["KICAD_MCP_PCB_FILE"] == str(pcb.resolve())
    assert "KICAD_MCP_SCH_FILE" not in params.env
    assert params.env["KICAD_MCP_OUTPUT_DIR"] == str(root.resolve() / "output")
    with pytest.raises(ValueError):
        project_worker_parameters(root, owner_project_file=project)
    other = tmp_path / "outside.kicad_pro"
    other.write_text("fixture")
    with pytest.raises(ValueError):
        project_worker_parameters(
            root, operating_mode="write", native_instance=identity, owner_project_file=other
        )
