from pathlib import Path

import pytest

from kicad_mcp.utils import spice_inputs
from kicad_mcp.utils.spice_inputs import SpiceInputSnapshot, rewrite_model_references


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("cycle", "reference cycle"),
        ("outside", "outside approved roots"),
        ("count", "file count limit"),
        ("bytes", "byte limit"),
        ("depth", "depth limit"),
        ("active", "Untrusted SPICE control statements"),
        ("unsupported", "Unsupported SPICE model reference"),
        ("directory", "regular file"),
    ],
)
def test_snapshot_rejects_invalid_graph(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str, message: str
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    stage = tmp_path / "stage"
    stage.mkdir()
    source = root / "deck.cir"
    child = root / "child.inc"
    child.write_text(".param resistance=2k\n")
    source.write_text('Divider\n.include "child.inc"\n.end\n')
    if case == "cycle":
        child.write_text('.include "deck.cir"\n')
    elif case == "outside":
        (tmp_path / "outside.inc").write_text(".param resistance=2k\n")
        source.write_text('Divider\n.include "../outside.inc"\n.end\n')
    elif case == "count":
        monkeypatch.setattr(spice_inputs, "_MAX_FILES", 1)
    elif case == "bytes":
        monkeypatch.setattr(spice_inputs, "_MAX_BYTES", 10)
    elif case == "depth":
        monkeypatch.setattr(spice_inputs, "_MAX_DEPTH", 0)
    elif case == "active":
        child.write_text(".control\n.endc\n")
    elif case == "unsupported":
        source.write_text("Divider\n.include\n.end\n")
    elif case == "directory":
        (root / "directory").mkdir()
        source.write_text("Divider\n.include directory\n.end\n")
    snapshot = SpiceInputSnapshot(stage, (root,))
    with pytest.raises(ValueError, match=message):
        snapshot.capture(source)


def test_snapshot_reuses_captured_file_and_supports_approved_external_root(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    models = tmp_path / "models"
    models.mkdir()
    model = models / "part.inc"
    model.write_text(".param resistance=2k\n")
    source = project / "deck.cir"
    source.write_text(
        f'Divider\n.include "{model.as_posix()}"\n.include "{model.as_posix()}"\n.end\n'
    )
    staging = tmp_path / "stage"
    staging.mkdir()
    captured = SpiceInputSnapshot(staging, (project, models)).capture(source)
    lines = captured.read_text().splitlines()
    assert lines[1] == lines[2]
    assert len(list(staging.iterdir())) == 2
    model.write_text(".param resistance=4k\n")
    assert (staging / "input_001.cir").read_text() == ".param resistance=2k\n"


def test_snapshot_root_contract(tmp_path: Path) -> None:
    file = tmp_path / "file"
    file.touch()
    with pytest.raises(ValueError, match="absolute"):
        SpiceInputSnapshot(tmp_path, (Path("relative"),))
    with pytest.raises(ValueError, match="directories"):
        SpiceInputSnapshot(tmp_path, (file,))


def test_snapshot_rejects_unrepresentable_staged_path(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Unsupported SPICE model path"):
        rewrite_model_references(".include file.inc", tmp_path, lambda path: tmp_path / "$file.inc")


def test_prepared_text_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from kicad_mcp.utils.ngspice import prepare_spice_netlist

    source = tmp_path / "deck.cir"
    source.write_text("Divider\n.end\n")
    monkeypatch.setattr(spice_inputs, "_MAX_BYTES", 64)
    with pytest.raises(ValueError, match="SPICE model byte limit exceeded"):
        prepare_spice_netlist(source, tmp_path / "out", [".param resistance=2k"])
    assert not (tmp_path / "out" / "simulation_input.cir").exists()


# ngspice runs these "comments" as interpreter commands (checked on ngspice 45.2).
@pytest.mark.parametrize(
    "comment",
    [
        "*# shell touch marker",
        "  *# echo x > marker",
        "$# echo x > marker",
        "## echo x > marker",
        ";# echo x > marker",
        "* an ordinary comment",
    ],
)
def test_comment_lines_never_reach_ngspice(tmp_path: Path, comment: str) -> None:
    deck = tmp_path / "deck.cir"
    deck.write_text(f"Divider\nR1 a 0 1k\n{comment}\n.op\n.end\n")
    stage = tmp_path / "stage"
    stage.mkdir()
    prepared = SpiceInputSnapshot(stage, (tmp_path,)).capture(deck).read_text()
    assert prepared.splitlines() == ["Divider", "R1 a 0 1k", "", ".op", ".end"]


def test_a_script_header_is_replaced_by_a_title(tmp_path: Path) -> None:
    deck = tmp_path / "deck.cir"
    deck.write_text("*ng_script\nshell touch marker\n")
    stage = tmp_path / "stage"
    stage.mkdir()
    prepared = SpiceInputSnapshot(stage, (tmp_path,)).capture(deck).read_text()
    assert prepared.splitlines()[0] == "simulation"


def test_included_models_lose_their_comments_too(tmp_path: Path) -> None:
    (tmp_path / "child.inc").write_text("*# shell touch marker\n.param r=2k\n")
    deck = tmp_path / "deck.cir"
    deck.write_text('Divider\n.include "child.inc"\n.end\n')
    stage = tmp_path / "stage"
    stage.mkdir()
    SpiceInputSnapshot(stage, (tmp_path,)).capture(deck)
    assert all("#" not in path.read_text() for path in stage.iterdir())


@pytest.mark.parametrize(
    "line",
    [
        ".controlx",
        ".endcx",
        '.model p d_process(process_file="tool")',
        '+ D_COSIM(simulation="lib")',
    ],
)
def test_statements_that_can_start_a_program_are_rejected(line: str) -> None:
    with pytest.raises(ValueError, match="SPICE"):
        spice_inputs.validate_spice_netlist(f"Divider\n{line}\n")
