from __future__ import annotations

from pathlib import Path

import pytest

from kicad_mcp.export.model_paths import board_with_installed_models
from kicad_mcp.export.pcb_file_formats import ExportPcbFileFormatsService

_REL = "Resistor_THT.3dshapes/R_Axial"


@pytest.fixture
def board(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    monkeypatch.delenv("KICAD6_3DMODEL_DIR", raising=False)
    models = tmp_path / "lib" / "3dmodels"
    (models / "Resistor_THT.3dshapes").mkdir(parents=True)
    (models / f"{_REL}.step").write_text("ISO-10303-21;", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    pcb = project / "demo.kicad_pcb"
    pcb.write_text(
        "(kicad_pcb\n"
        f'\t(footprint "A" (model "${{KICAD6_3DMODEL_DIR}}/{_REL}.wrl"))\n'
        '\t(footprint "B" (model "${KIPRJMOD}/shapes/tube.wrl"))\n'
        ")\n",
        encoding="utf-8",
    )
    return pcb, models


def test_old_library_model_points_at_the_installed_step_file(board: tuple[Path, Path]) -> None:
    pcb, models = board
    original = pcb.read_bytes()

    with board_with_installed_models(pcb, models) as staged:
        text = staged.read_text(encoding="utf-8")
        assert staged != pcb
        assert f'(model "{(models / _REL).as_posix()}.step"' in text
        assert f'(model "{pcb.parent.as_posix()}/shapes/tube.wrl"' in text
        kept = staged

    assert not kept.exists()
    assert pcb.read_bytes() == original
    assert [path.name for path in pcb.parent.iterdir()] == ["demo.kicad_pcb"]


def test_board_is_used_as_is_when_nothing_can_be_improved(
    board: tuple[Path, Path], tmp_path: Path
) -> None:
    pcb, _ = board
    for models in (None, tmp_path / "missing"):
        with board_with_installed_models(pcb, models) as staged:
            assert staged == pcb


def test_model_path_cannot_leave_the_library(board: tuple[Path, Path]) -> None:
    pcb, models = board
    (models.parent / "secret.step").write_text("ISO-10303-21;", encoding="utf-8")
    pcb.write_text(
        '(kicad_pcb (footprint "A" (model "${KICAD6_3DMODEL_DIR}/../secret.wrl")))',
        encoding="utf-8",
    )

    with board_with_installed_models(pcb, models) as staged:
        assert staged == pcb


def _service(pcb: Path, out: Path, *, writes: bool, output: str) -> ExportPcbFileFormatsService:
    def run_cli(*_args: str) -> tuple[int, str, str]:
        if writes:
            out.write_text("ISO-10303-21; new", encoding="utf-8")
        return 2, output, ""

    return ExportPcbFileFormatsService(
        get_pcb_file=lambda: pcb,
        is_supported=lambda _name: True,
        resolve_output_file=lambda *_args, **_kwargs: out,
        active_variant_args=lambda _name: [],
        run_cli=run_cli,
    )


def test_step_written_without_some_models_is_reported_as_incomplete_not_failed(
    board: tuple[Path, Path], tmp_path: Path
) -> None:
    out = tmp_path / "board.step"
    output = (
        "Could not add 3D model for C1.\nFile not found: x.wrl\n"
        "Cannot use VRML models when exporting to non-mesh formats.\n"
        "STEP file 'board.step' created.\n"
    )

    result = _service(board[0], out, writes=True, output=output).export("step")

    assert f"STEP model exported to {out}" in result
    assert "failed" not in result
    assert "C1" in result
    assert "VRML" in result


def test_leftover_step_file_is_not_mistaken_for_a_new_export(
    board: tuple[Path, Path], tmp_path: Path
) -> None:
    out = tmp_path / "board.step"
    out.write_text("ISO-10303-21; old", encoding="utf-8")

    result = _service(board[0], out, writes=False, output="Failed to load board").export("step")

    assert "STEP export failed" in result
