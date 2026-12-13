"""Confinement of CLI and design-spec artifacts before project selection."""

from pathlib import Path

import pytest

from kicad_mcp.config import get_config
from kicad_mcp.project import design_spec
from kicad_mcp.tools import footprint, jobset, manufacturing_imports, symbol, upgrade
from tests.unit.test_unsafe_path_tool_errors import _register


@pytest.fixture
def workspace(monkeypatch, tmp_path, fake_cli) -> Path:
    root = tmp_path / "workspace"
    root.mkdir()
    monkeypatch.setenv("KICAD_MCP_WORKSPACE_ROOT", str(root))
    monkeypatch.setenv("KICAD_MCP_OUTPUT_DIR", str(root / "output"))
    monkeypatch.chdir(root)
    assert get_config().project_dir is None
    for directory in (root, tmp_path):
        for name in (
            "board.kicad_pro",
            "jobs.kicad_jobset",
            "lib.kicad_sym",
            "fp.kicad_mod",
            "board.kicad_pcb",
            "spec.md",
        ):
            (directory / name).write_text('{"jobs":[]}', encoding="utf-8")
    return root


@pytest.mark.parametrize(
    "case",
    [
        "symbol_input",
        "symbol_output",
        "symbol_upgrade_input",
        "symbol_upgrade_output",
        "footprint_input",
        "footprint_output",
        "footprint_upgrade_input",
        "footprint_upgrade_output",
        "jobset_input",
        "jobset_output",
        "jobset_project",
        "jobset_validate",
        "design_spec",
        "upgrade_input",
        "upgrade_output",
        "manufacturing_import",
    ],
)
def test_outside_workspace_rejected(workspace, monkeypatch, case) -> None:
    outside = workspace.parent

    def no_cli(*args: object, **kwargs: object) -> None:
        pytest.fail("CLI invoked before path confinement")

    for module in (footprint, symbol, jobset, upgrade):
        monkeypatch.setattr(module, "_run_cli", no_cli)
    tools = {**_register(footprint), **_register(symbol), **_register(jobset), **_register(upgrade)}
    calls = {
        "symbol_input": lambda: tools["sym_export_svg"](input_file=str(outside / "lib.kicad_sym")),
        "symbol_output": lambda: tools["sym_export_svg"](
            input_file="lib.kicad_sym", output_dir=str(outside)
        ),
        "symbol_upgrade_input": lambda: tools["sym_upgrade"](
            input_file=str(outside / "lib.kicad_sym")
        ),
        "symbol_upgrade_output": lambda: tools["sym_upgrade"](
            input_file="lib.kicad_sym", output_file=str(outside / "lib.kicad_sym")
        ),
        "footprint_input": lambda: tools["fp_export_svg"](input_path=str(outside / "fp.kicad_mod")),
        "footprint_output": lambda: tools["fp_export_svg"](
            input_path="fp.kicad_mod", output_dir=str(outside)
        ),
        "footprint_upgrade_input": lambda: tools["fp_upgrade"](
            input_path=str(outside / "fp.kicad_mod")
        ),
        "footprint_upgrade_output": lambda: tools["fp_upgrade"](
            input_path="fp.kicad_mod", output_file=str(outside / "fp.kicad_mod")
        ),
        "jobset_input": lambda: jobset.jobset_run(
            project_file="board.kicad_pro", jobset_file=str(outside / "jobs.kicad_jobset")
        ),
        "jobset_output": lambda: jobset.jobset_run(
            project_file="board.kicad_pro", jobset_file="jobs.kicad_jobset", output=str(outside)
        ),
        "jobset_project": lambda: jobset.jobset_run(
            project_file=str(outside / "board.kicad_pro"), jobset_file="jobs.kicad_jobset"
        ),
        "jobset_validate": lambda: jobset.jobset_validate(str(outside / "jobs.kicad_jobset")),
        "design_spec": lambda: design_spec._read_design_spec_markdown(
            path=str(outside / "spec.md"), markdown=None
        ),
        "upgrade_input": lambda: tools["pcb_upgrade"](input_file=str(outside / "board.kicad_pcb")),
        "upgrade_output": lambda: tools["pcb_upgrade"](
            input_file="board.kicad_pcb", output_file=str(outside / "board.kicad_pcb")
        ),
        "manufacturing_import": lambda: manufacturing_imports._resolve_path(
            str(outside / "board.kicad_pcb")
        ),
    }
    with pytest.raises(ValueError):
        calls[case]()


def test_workspace_relative_paths_are_allowed(workspace, monkeypatch) -> None:
    monkeypatch.chdir(workspace.parent)
    assert "Found 0 jobs" in jobset.jobset_validate("jobs.kicad_jobset")
    assert manufacturing_imports._resolve_path("board.kicad_pcb") == workspace / "board.kicad_pcb"


def test_project_argument_stays_in_active_project(workspace, monkeypatch) -> None:
    project = workspace / "project"
    project.mkdir()
    (project / "jobs.kicad_jobset").write_text('{"jobs":[]}', encoding="utf-8")
    monkeypatch.setattr(get_config(), "project_dir", project)
    with pytest.raises(ValueError):
        jobset.jobset_run(
            project_file=str(workspace / "board.kicad_pro"), jobset_file="jobs.kicad_jobset"
        )


@pytest.mark.parametrize(
    ("module", "tool", "argument", "filename", "subdir"),
    [
        (symbol, "sym_export_svg", "input_file", "lib.kicad_sym", "symbols"),
        (footprint, "fp_export_svg", "input_path", "fp.kicad_mod", "footprints"),
    ],
)
@pytest.mark.parametrize("explicit_output", [True, False])
def test_svg_export_from_outside_workspace(
    workspace, monkeypatch, module, tool, argument, filename, subdir, explicit_output
) -> None:
    monkeypatch.chdir(workspace.parent)
    monkeypatch.delenv("KICAD_MCP_OUTPUT_DIR")
    cfg = get_config()
    monkeypatch.setattr(cfg, "output_dir", None)
    assert cfg.project_dir is None
    commands = []

    def run_cli(*args: str) -> tuple[int, str, str]:
        commands.append(args)
        return 0, "", ""

    monkeypatch.setattr(module, "_run_cli", run_cli)
    kwargs = {argument: filename}
    expected = workspace / "custom" if explicit_output else workspace / "output" / subdir
    if explicit_output:
        kwargs["output_dir"] = "custom"
    result = _register(module)[tool](**kwargs)
    assert "exported successfully" in result
    assert len(commands) == 1
    assert commands[0][commands[0].index("--output") + 1] == str(expected)
    assert not (workspace.parent / "output").exists()
    if explicit_output:
        assert not (workspace / "output").exists()
