"""Sheet links handed to kicad-cli must not leave the project or workspace.

Every rejected form below was opened by ``kicad-cli`` 10.0.9 (or is refused to stay
on the safe side), so a check that only understands the way KiCad writes its own
files is not enough.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kicad_mcp.errors import UnsafePathError
from kicad_mcp.schematic.sheet_guard import assert_sheet_links_confined
from kicad_mcp.tools import export_support


def _sheet(properties: str) -> str:
    return (
        '(sheet (at 50.8 50.8) (size 20.32 20.32) (uuid "11111111-0000-4000-8000-000000000001")\n'
        '  (property "Sheetname" "sub" (at 50.8 50 0))\n'
        f"  {properties}\n"
        ")"
    )


def _schematic(path: Path, body: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f'(kicad_sch (version 20250114) (generator "pytest")\n{body}\n)\n',
        encoding="utf-8",
    )
    return path


def _project(tmp_path: Path, body: str) -> tuple[Path, Path]:
    project = tmp_path / "ws" / "board"
    _schematic(tmp_path / "ws" / "private" / "secret.kicad_sch")
    _schematic(tmp_path / "private" / "secret.kicad_sch")
    (tmp_path / "private" / "secret.txt").write_text("(kicad_sch)\n", encoding="utf-8")
    return project, _schematic(project / "board.kicad_sch", body)


@pytest.mark.parametrize(
    "properties",
    [
        '(property "Sheetfile" "../../private/secret.kicad_sch")',
        '(property "Sheetfile" "../../private/secret.txt")',
        '(property "Sheet file" "../../private/secret.kicad_sch")',
        '(property "sheetfile" "../../private/secret.kicad_sch")',
        "(property Sheetfile ../../private/secret.kicad_sch)",
        '(property "Sheetfile""../../private/secret.kicad_sch")',
        '(property private "Sheetfile" "../../private/secret.kicad_sch")',
        '(property\r"Sheetfile"\r"../../private/secret.kicad_sch")',
        r'(property "Sheetfile" "..\\..\\private\\secret.kicad_sch")',
        r'(property "Sheetfile" "\x2e\x2e/\x2e\x2e/private/secret.kicad_sch")',
        r'(property "Sheetfile" "\056\056/\056\056/private/secret.kicad_sch")',
        r'(property "\x53heetfile" "../../private/secret.kicad_sch")',
        '(property "Sheetfile" "~/secret.kicad_sch")',
        '(property "Sheetfile" "${SECRETDIR}/secret.kicad_sch")',
        '(property "Sheetfile" "%SECRETDIR%/secret.kicad_sch")',
        '(property "Sheetfile" "/etc/secret.kicad_sch")',
        '(property "Sheetfile" "C:/private/secret.kicad_sch")',
        '(property "Sheetfile" "nope/../../../private/secret.kicad_sch")',
        '(property "Sheetfile" " ../../private/secret.kicad_sch ")',
        '(property "Sheetfile" "") (property "Sheetfile" "../../private/secret.kicad_sch")',
        '(property "Sheetfile" "../../private/\nsecret.kicad_sch")',
    ],
)
def test_links_outside_the_project_are_refused(tmp_path: Path, properties: str) -> None:
    project, root = _project(tmp_path, _sheet(properties))

    with pytest.raises(UnsafePathError):
        assert_sheet_links_confined(root, project)


@pytest.mark.parametrize("comment", ['# "', "# ))))", "   # (sheet"])
def test_a_comment_line_cannot_hide_a_link(tmp_path: Path, comment: str) -> None:
    link = '(property "Sheetfile" "../../private/secret.kicad_sch")'
    project, root = _project(tmp_path, f"{comment}\n{_sheet(link)}")

    with pytest.raises(UnsafePathError):
        assert_sheet_links_confined(root, project)


def test_a_child_sheet_is_checked_too(tmp_path: Path) -> None:
    project, root = _project(tmp_path, _sheet('(property "Sheetfile" "sub/child.kicad_sch")'))
    _schematic(
        project / "sub" / "child.kicad_sch",
        _sheet('(property "Sheetfile" "../../../private/secret.kicad_sch")'),
    )

    with pytest.raises(UnsafePathError):
        assert_sheet_links_confined(root, project)


def test_a_symlinked_child_sheet_is_refused(tmp_path: Path) -> None:
    project, root = _project(tmp_path, _sheet('(property "Sheetfile" "linked.kicad_sch")'))
    try:
        (project / "linked.kicad_sch").symlink_to(tmp_path / "private" / "secret.kicad_sch")
    except OSError:
        pytest.skip("symlinks are not available")

    with pytest.raises(UnsafePathError):
        assert_sheet_links_confined(root, project)


def test_the_error_does_not_name_the_outside_path(tmp_path: Path) -> None:
    link = '(property "Sheetfile" "../../private/secret.kicad_sch")'
    project, root = _project(tmp_path, _sheet(link))

    with pytest.raises(UnsafePathError) as refused:
        assert_sheet_links_confined(root, project)

    assert "secret" not in str(refused.value)
    assert "board.kicad_sch" in str(refused.value)


@pytest.mark.parametrize(
    "link",
    [
        "sub/child.kicad_sch",
        "./sub/child.kicad_sch",
        r"sub\\child.kicad_sch",
        "sub/../sub/child.kicad_sch",
        "missing.kicad_sch",
    ],
)
def test_links_inside_the_project_are_allowed(tmp_path: Path, link: str) -> None:
    project, root = _project(tmp_path, _sheet(f'(property "Sheetfile" "{link}")'))
    _schematic(
        project / "sub" / "child.kicad_sch",
        _sheet('(property "Sheetfile" "../board.kicad_sch")'),
    )

    assert_sheet_links_confined(root, project)


def test_a_sheet_shared_inside_the_workspace_is_allowed(tmp_path: Path) -> None:
    link = '(property "Sheetfile" "../private/secret.kicad_sch")'
    _, root = _project(tmp_path, _sheet(link))

    assert_sheet_links_confined(root, tmp_path / "ws")


def test_a_staged_copy_outside_the_workspace_is_confined_to_itself(tmp_path: Path) -> None:
    link = '(property "Sheetfile" "../../private/secret.kicad_sch")'
    _, root = _project(tmp_path, _sheet(link))

    with pytest.raises(UnsafePathError):
        assert_sheet_links_confined(root, tmp_path / "elsewhere")


def test_other_text_with_dollars_and_escapes_is_not_a_link(tmp_path: Path) -> None:
    project, root = _project(
        tmp_path,
        '(text "cost $5 \\"quoted\\" 100%")\n'
        + _sheet('(property "Note" "${TITLE}\\nsecond line")'),
    )

    assert_sheet_links_confined(root, project)


@pytest.mark.parametrize(
    "arguments",
    [
        ("sch", "erc", "--output", "report.json", "{sch}"),
        ("sch", "erc", "--input", "{sch}", "--output", "report.json"),
        ("sch", "export", "bom", "--output", "bom.csv", "{sch}"),
        ("sch", "upgrade", "--force", "{sch}"),
        ("pcb", "drc", "--schematic-parity", "{pcb}"),
        ("jobset", "run", "--file", "{jobset}", "{pro}"),
    ],
)
def test_kicad_cli_is_not_started_for_an_escaping_hierarchy(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch, arguments: tuple[str, ...]
) -> None:
    sch = sample_project / "demo.kicad_sch"
    _schematic(sch, _sheet('(property "Sheetfile" "../private/secret.kicad_sch")'))
    jobset = sample_project / "demo.kicad_jobset"
    jobset.write_text('{"jobs": []}', encoding="utf-8")
    names = {
        "{sch}": str(sch),
        "{pcb}": str(sample_project / "demo.kicad_pcb"),
        "{pro}": str(sample_project / "demo.kicad_pro"),
        "{jobset}": str(jobset),
    }
    monkeypatch.setattr(
        export_support.subprocess,
        "run",
        lambda *a, **k: pytest.fail("kicad-cli must not start"),
    )
    from kicad_mcp.config import get_config

    get_config().project_dir = sample_project

    with pytest.raises(UnsafePathError):
        export_support._run_cli(*(names.get(item, item) for item in arguments))
