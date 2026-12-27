"""A project-scoped worker never uses a document of another project."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp import connection
from kicad_mcp.config import get_config, reset_config
from kicad_mcp.project.stdio_worker import project_worker_parameters
from kicad_mcp.tools import schematic


def _board(folder: object, name: object = "main.kicad_pcb") -> SimpleNamespace:
    return SimpleNamespace(name=name, get_project=lambda: SimpleNamespace(path=folder))


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "selected"
    folder.mkdir()
    (tmp_path / "other").mkdir()
    for suffix in (".kicad_pro", ".kicad_pcb", ".kicad_sch"):
        (folder / f"main{suffix}").write_text("", encoding="utf-8")
    monkeypatch.setenv("KICAD_MCP_PROJECT_DIR", str(folder))
    monkeypatch.setenv("KICAD_MCP_PROJECT_FILE", str(folder / "main.kicad_pro"))
    monkeypatch.setenv("KICAD_MCP_PCB_FILE", str(folder / "main.kicad_pcb"))
    monkeypatch.setenv("KICAD_MCP_SCH_FILE", str(folder / "main.kicad_sch"))
    monkeypatch.setenv("KICAD_MCP_PROJECT_BOARD_ONLY", "true")
    reset_config()
    return folder


def _open(monkeypatch: pytest.MonkeyPatch, board: object) -> None:
    monkeypatch.setattr(connection, "_session", SimpleNamespace(board=lambda: board))


def test_the_selected_projects_board_is_used(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for folder in (str(project), project.as_posix()):
        board = _board(folder)
        _open(monkeypatch, board)
        assert connection.get_board() is board


def test_a_board_of_another_project_is_never_returned(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> object:
        raise RuntimeError("KiCad did not answer")

    other = project.parent / "other"
    for board in (
        _board(str(other)),
        _board(str(project), "copy.kicad_pcb"),
        _board(str(project), None),
        _board(""),
        _board("selected"),
        _board(None),
        _board(str(project.parent / "missing")),
        SimpleNamespace(name="main.kicad_pcb"),
        SimpleNamespace(name="main.kicad_pcb", get_project=broken),
    ):
        _open(monkeypatch, board)
        with pytest.raises(connection.KiCadConnectionError, match="another project"):
            connection.get_board()


def test_without_a_selected_board_nothing_open_is_used(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    get_config().pcb_file = None
    _open(monkeypatch, _board(str(project)))
    with pytest.raises(connection.KiCadConnectionError, match="another project"):
        connection.get_board()


def test_a_local_server_still_uses_the_open_board(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("KICAD_MCP_PROJECT_BOARD_ONLY")
    reset_config()
    board = _board(str(project.parent / "other"))
    _open(monkeypatch, board)
    assert connection.get_board() is board


def test_every_project_worker_is_limited_to_its_own_board(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("KICAD_MCP_PROJECT_BOARD_ONLY", "false")
    for mode in ("readonly", "write"):
        env = project_worker_parameters(tmp_path, operating_mode=mode).env
        assert env is not None
        assert env["KICAD_MCP_PROJECT_BOARD_ONLY"] == "true"


class _Editor:
    """Stands in for KiCad with several schematics open."""

    def __init__(self, *folders: str) -> None:
        from kipy.proto.common.types.base_types_pb2 import DocumentSpecifier

        self.documents = []
        for folder in folders:
            document = DocumentSpecifier()
            document.project.path = folder
            self.documents.append(document)
        self.reloaded: list[str] = []
        self._client = SimpleNamespace(
            send=lambda command, _reply: self.reloaded.append(command.document.project.path)
        )

    def get_open_documents(self, _kind: object) -> list[object]:
        return self.documents


def test_only_the_edited_projects_schematic_is_reloaded(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = str(project.parent / "other")
    editor = _Editor(other, str(project))
    monkeypatch.setattr(schematic, "get_kicad", lambda: editor)
    assert "reload request was sent" in schematic._reload_schematic_via_ipc()
    assert editor.reloaded == [str(project)]

    editor = _Editor(other, "")
    monkeypatch.setattr(schematic, "get_kicad", lambda: editor)
    assert "No open KiCad schematic" in schematic._reload_schematic_via_ipc()
    assert editor.reloaded == []
