"""Regression tests: default outputs must not leave the project through committed links.

``test_committed_symlink_writers`` covers fixed-name state files. This module covers what
a tool derives on its own: backup and staging directories, and default export names that
are handed to ``kicad-cli`` or opened directly. An untrusted project can commit a link
under each of those names.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from kicad_mcp.config import reset_config
from kicad_mcp.errors import UnsafePathError
from kicad_mcp.pcb.offline_outline import (
    OUTLINE_WRITE_VERSIONS,
    OutlineSpec,
    apply_outline_to_file,
)
from kicad_mcp.server import build_server
from kicad_mcp.tools import schematic
from tests.conftest import call_tool_text

BOARD = (
    f'(kicad_pcb\n\t(version {next(iter(OUTLINE_WRITE_VERSIONS))})\n\t(generator "pcbnew")\n'
    '\t(layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))\n)\n'
)
CPL = "Ref,Val,Package,PosX,PosY,Rot,Side\nU1,x,SOT-23,1,2,0,top\n"
# Writes through whatever sits at --output, like a CLI that knows nothing about links.
NAIVE_CLI = """#!{python}
import json, pathlib, sys
args = sys.argv[1:]
if "--output" in args:
    out = pathlib.Path(args[args.index("--output") + 1])
    if out.is_dir():
        out = out / "demo.svg"
    if "drc" in args:
        out.write_text(json.dumps({{"violations": []}}))
    else:
        out.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>')
"""


@pytest.fixture
def project(sample_project: Path, fake_cli: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    if sys.platform == "win32":
        pytest.skip("needs an executable script as kicad-cli")
    fake_cli.write_text(NAIVE_CLI.format(python=sys.executable), encoding="utf-8")
    monkeypatch.setenv("KICAD_MCP_WORKSPACE_ROOT", str(sample_project))
    reset_config()
    return sample_project


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    path = tmp_path / "outside"
    path.mkdir()
    (path / "victim").write_bytes(b"unchanged")
    return path


def _link(path: Path, target: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")


def _assert_untouched(outside: Path) -> None:
    assert {item.name: item.read_bytes() for item in outside.iterdir()} == {"victim": b"unchanged"}


async def _call(name: str, arguments: dict[str, Any]) -> str:
    """Call a tool; a refusal may be a tool error or a plain message."""
    try:
        return await call_tool_text(build_server("full"), name, arguments)
    except Exception as exc:  # noqa: BLE001 - the filesystem assertions decide the outcome
        return f"{type(exc).__name__}: {exc}"


def _ok_cli(*args: str) -> tuple[int, str, str]:
    if args[:2] == ("pcb", "drc"):
        Path(args[args.index("--output") + 1]).write_text(
            json.dumps({"violations": []}), encoding="utf-8"
        )
    return 0, "", ""


# --- file-backed board writers: the backup directory -----------------------------------


@pytest.mark.parametrize("kind", ["symlink", "dangling", "file"])
def test_board_publish_refuses_unsafe_backup_directory(
    tmp_path: Path, outside: Path, kind: str
) -> None:
    root = tmp_path / "board"
    root.mkdir()
    board = root / "demo.kicad_pcb"
    board.write_bytes(BOARD.encode())
    backups = root / ".kicad-mcp-backups"
    if kind == "file":
        backups.write_bytes(b"not a directory")
    else:
        _link(backups, outside if kind == "symlink" else outside / "missing")

    with pytest.raises(UnsafePathError):
        apply_outline_to_file(board, OutlineSpec(0, 0, 9, 9), allowed_root=root, run_cli=_ok_cli)

    assert board.read_bytes() == BOARD.encode()
    assert {item.name for item in root.iterdir()} == {board.name, backups.name}
    _assert_untouched(outside)


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("pcb_set_board_outline_file", {"width_mm": 9, "height_mm": 9}),
        (
            "pcb_add_copper_file",
            {"tracks": [{"x1_mm": 0, "y1_mm": 0, "x2_mm": 5, "y2_mm": 0, "layer": "F.Cu"}]},
        ),
    ],
)
@pytest.mark.parametrize("linked", [False, True])
async def test_board_file_tools_keep_backups_in_the_project(
    project: Path, outside: Path, tool: str, arguments: dict[str, Any], linked: bool
) -> None:
    board = project / "demo.kicad_pcb"
    board.write_bytes(BOARD.encode())
    backups = project / ".kicad-mcp-backups"
    if linked:
        _link(backups, outside)

    result = await _call(tool, arguments)

    _assert_untouched(outside)
    if linked:
        assert board.read_bytes() == BOARD.encode(), result
    else:
        assert board.read_bytes() != BOARD.encode(), result
        assert [item.read_bytes() for item in backups.iterdir()] == [BOARD.encode()]


# --- default names that a tool opens or replaces itself --------------------------------


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize("linked", ["output", "output/footprints"])
async def test_footprint_generator_refuses_linked_default_directory(
    project: Path, outside: Path, linked: str
) -> None:
    link = project / linked
    if link.is_dir():
        link.rmdir()
    _link(link, outside)

    await _call("lib_generate_footprint_ipc7351", {"package": "0402"})

    _assert_untouched(outside)


@pytest.mark.anyio
@pytest.mark.mcp_mode("manufacturing")
@pytest.mark.parametrize("linked", [False, True])
async def test_cpl_correction_refuses_dangling_default_output(
    project: Path, outside: Path, linked: bool
) -> None:
    (project / "cpl.csv").write_text(CPL, encoding="utf-8")
    corrected = project / "cpl_jlcpcb_corrected.csv"
    if linked:
        _link(corrected, outside / "created-by-link")

    result = await _call(
        "mfg_correct_cpl_rotations",
        {"cpl_csv_path": "cpl.csv", "dry_run": False, "confirm": True},
    )

    _assert_untouched(outside)
    assert linked or corrected.read_text(encoding="utf-8").startswith("Ref,Val"), result


# --- schematic renders -----------------------------------------------------------------


@pytest.fixture
def renderable(project: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(schematic, "_schematic_has_renderable_content", lambda _data: True)
    monkeypatch.setattr(
        schematic, "_load_schematic_visual_diff", lambda _path: _diff_state(project)
    )
    (project / "output").mkdir(exist_ok=True)
    return project


def _diff_state(project: Path) -> dict[str, Any]:
    source = project / "demo.kicad_sch"
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    return {"before_snapshot": str(source), "after_sha256": digest}


RENDERS = "output/schematic-renders"


@pytest.mark.anyio
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize(
    ("tool", "link", "target"),
    [
        ("sch_render_png", None, None),
        ("sch_render_png", "demo.png", "victim"),
        ("sch_render_png", "demo.png", "created-by-link"),
        ("sch_render_png", "_svg", "."),
        ("sch_render_png", "_svg/demo.svg", "victim"),
        ("sch_render_visual_diff", None, None),
        ("sch_render_visual_diff", "demo-visual-diff.png", "victim"),
        ("sch_render_visual_diff", "_visual-diff", "."),
        ("sch_render_visual_diff", "_visual-diff/demo-visual-diff-before.png", "victim"),
        ("sch_render_visual_diff", "_visual-diff/_svg", "."),
    ],
)
async def test_schematic_renders_stay_in_the_project(
    renderable: Path, outside: Path, tool: str, link: str | None, target: str | None
) -> None:
    if link is not None and target is not None:
        _link(renderable / RENDERS / link, outside if target == "." else outside / target)

    result = await _call(tool, {})

    _assert_untouched(outside)
    if link is None:
        name = "demo.png" if tool == "sch_render_png" else "demo-visual-diff.png"
        assert (renderable / RENDERS / name).is_file(), result


# --- default names handed to kicad-cli -------------------------------------------------


@pytest.mark.anyio
@pytest.mark.mcp_mode("manufacturing")
@pytest.mark.parametrize(
    ("tool", "arguments", "link"),
    [
        ("fp_export", {"format": "step"}, "output/footprints/demo.step"),
        ("fp_export_svg", {"input_path": "lib.pretty"}, "output/footprints/demo.svg"),
        (
            "fp_upgrade",
            {"input_path": "lib.pretty", "dry_run": False},
            "output/upgraded/lib.pretty",
        ),
        ("sym_export", {"format": "svg"}, "output/symbols/demo.svg"),
        ("sym_export_svg", {"input_file": "lib.kicad_sym"}, "output/symbols/demo.svg"),
        (
            "sym_upgrade",
            {"input_file": "lib.kicad_sym", "dry_run": False},
            "output/upgraded/upgraded_lib.kicad_sym",
        ),
        ("jobset_export", {}, "output/jobset/demo.zip"),
    ],
)
@pytest.mark.parametrize("linked", [False, True])
async def test_cli_exports_refuse_linked_default_output(
    project: Path, outside: Path, tool: str, arguments: dict[str, Any], link: str, linked: bool
) -> None:
    (project / "lib.pretty").mkdir()
    (project / "lib.kicad_sym").write_text("(kicad_symbol_lib)", encoding="utf-8")
    if linked:
        _link(project / link, outside / "victim")

    result = await _call(tool, arguments)

    _assert_untouched(outside)
    assert linked or (project / link).is_file(), result
