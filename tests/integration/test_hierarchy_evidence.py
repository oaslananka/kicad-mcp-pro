import hashlib
import os
import shutil
from pathlib import Path

import pytest

from kicad_mcp.config import reset_config
from kicad_mcp.server import build_server
from kicad_mcp.tools import schematic_transfer, validation
from tests.conftest import call_tool_text


def _add_sheet(path: Path, name: str) -> None:
    content = path.read_text(encoding="utf-8").rstrip()
    assert content.endswith(")")
    path.write_text(
        content[:-1] + f"\n(sheet (at 10 10) (size 20 20) "
        f'(property "Sheetname" "{name}") '
        f'(property "Sheetfile" "{name}.kicad_sch"))\n)\n',
        encoding="utf-8",
    )


@pytest.mark.anyio
@pytest.mark.parametrize("nested", [False, True])
async def test_native_erc_result_blocks_changed_linked_sheet(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch, nested: bool
) -> None:
    root = sample_project / "demo.kicad_sch"
    child = sample_project / "child.kicad_sch"
    child.write_bytes(root.read_bytes())
    _add_sheet(root, "child")
    target = child
    if nested:
        target = sample_project / "grandchild.kicad_sch"
        target.write_bytes(child.read_bytes())
        _add_sheet(child, "grandchild")
    server = build_server("full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    def changed_erc(report_name: str) -> tuple[Path, dict, None]:
        target.write_bytes(target.read_bytes() + b"\n")
        return sample_project / report_name, {"sheets": [{"path": "/", "violations": []}]}, None

    monkeypatch.setattr(validation, "_run_erc_report", changed_erc)
    result = await call_tool_text(server, "schematic_quality_gate", {})
    assert "Schematic quality gate: BLOCKED" in result
    assert "changed during analysis" in result


def test_erc_sheet_inventory_deduplicates_reused_files_and_ignores_notes(tmp_path: Path) -> None:
    root = tmp_path / "demo.kicad_sch"
    child = tmp_path / "child.kicad_sch"
    child.write_text("(kicad_sch)", encoding="utf-8")
    root.write_text('(kicad_sch (text "(sheet fake)") )', encoding="utf-8")
    _add_sheet(root, "child")
    _add_sheet(root, "child")
    revisions = validation._capture_erc_sheet_revisions(root)
    assert {item.path for item in revisions} == {root, child}
    assert len(revisions) == 2
    validation._verify_erc_sheet_revisions(revisions)


@pytest.mark.parametrize(
    "content",
    [
        "(not_schematic)",
        "(kicad_sch (sheet))",
        '(kicad_sch (sheet (property "Sheetfile" "")))',
        '(kicad_sch (sheet (property "Sheetfile" "a.kicad_sch") '
        '(property "Sheetfile" "b.kicad_sch")))',
    ],
)
def test_invalid_hierarchy_source_refused(tmp_path: Path, content: str) -> None:
    root = tmp_path / "demo.kicad_sch"
    root.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        validation._capture_erc_sheet_revisions(root)


@pytest.mark.parametrize("filename", ["missing", "../outside"])
def test_missing_or_outside_link_refused(tmp_path: Path, filename: str) -> None:
    root = tmp_path / "demo.kicad_sch"
    root.write_text("(kicad_sch)", encoding="utf-8")
    _add_sheet(root, filename)
    with pytest.raises(ValueError):
        validation._capture_erc_sheet_revisions(root)


def test_hierarchy_evidence_limits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "demo.kicad_sch"
    child = tmp_path / "child.kicad_sch"
    child.write_text("(kicad_sch)", encoding="utf-8")
    root.write_text("(kicad_sch)", encoding="utf-8")
    _add_sheet(root, "child")
    with monkeypatch.context() as limited:
        limited.setattr(schematic_transfer, "_MAX_ERC_SHEETS", 1)
        with pytest.raises(ValueError, match="sheet limit"):
            validation._capture_erc_sheet_revisions(root)
    monkeypatch.setattr(schematic_transfer, "_MAX_ERC_SHEET_BYTES", 1)
    with pytest.raises(ValueError, match="size limit"):
        validation._capture_erc_sheet_revisions(root)


@pytest.mark.anyio
async def test_native_erc_hierarchy_rejects_stale_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configured_cli = os.environ.get("KICAD_NATIVE_ANALYSIS_CLI")
    if not configured_cli:
        pytest.skip("Explicit native KiCad analysis executable required")
    cli = Path(configured_cli).resolve(strict=True)
    assert cli.is_file()
    fixture = Path(__file__).resolve().parents[1] / "fixtures/native_hierarchy"
    project = tmp_path / "project"
    project.mkdir()
    sources = sorted(fixture.glob("*.kicad_sch"))
    assert len(sources) == 2
    original = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
    for source in sources:
        shutil.copy2(source, project / source.name)
    (project / "main.kicad_pro").write_text('{"meta":{"version":1}}', encoding="utf-8")
    for key, value in {
        "KICAD_CONFIG_HOME": str(tmp_path / "config"),
        "KICAD_DOCUMENTS_HOME": str(tmp_path / "documents"),
        "KICAD_MCP_KICAD_CLI": str(cli),
        "KICAD_MCP_PROJECT_DIR": str(project),
        "KICAD_MCP_WORKSPACE_ROOT": str(project),
        "KICAD_MCP_OUTPUT_DIR": str(project / "output"),
        "KICAD_MCP_HEADLESS": "true",
        "KICAD_MCP_KICAD_SOCKET_PATH": str(tmp_path / "unbound.sock"),
    }.items():
        monkeypatch.setenv(key, value)
    reset_config()
    server = build_server("full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(project)})
    run_erc = validation._run_erc_report
    reports: list[dict[str, object]] = []

    def checked_erc(report_name: str) -> tuple[Path, dict[str, object] | None, str | None]:
        path, report, error = run_erc(report_name)
        assert report is not None, error
        reports.append(report)
        if len(reports) == 2:
            child = project / "child.kicad_sch"
            child.write_bytes(child.read_bytes() + b"\n")
        return path, report, error

    monkeypatch.setattr(validation, "_run_erc_report", checked_erc)
    before = await call_tool_text(server, "schematic_quality_gate", {})
    assert any(f"Schematic quality gate: {status}" in before for status in ("PASS", "FAIL"))
    assert {
        p.name: hashlib.sha256((project / p.name).read_bytes()).hexdigest() for p in sources
    } == original
    after = await call_tool_text(server, "schematic_quality_gate", {})
    assert "Schematic quality gate: BLOCKED" in after
    assert "changed during analysis" in after
    assert len(reports) == 2
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sources} == original


def test_capture_rejects_redirected_sheet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "demo.kicad_sch"
    replacement = tmp_path / "other.kicad_sch"
    root.write_text("(kicad_sch)", encoding="utf-8")
    replacement.write_text("(kicad_sch)", encoding="utf-8")
    monkeypatch.setattr(schematic_transfer, "resolve_under", lambda _root, _path: replacement)
    with pytest.raises(ValueError, match="Redirected schematic sheet"):
        validation._capture_erc_sheet_revisions(root)


def test_verify_rejects_redirect_after_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "demo.kicad_sch"
    root.write_text("(kicad_sch)", encoding="utf-8")
    revisions = validation._capture_erc_sheet_revisions(root)
    original = Path.resolve

    def redirected(path: Path, strict: bool = False) -> Path:
        if path == root:
            return tmp_path / "other.kicad_sch"
        return original(path, strict=strict)

    monkeypatch.setattr(Path, "resolve", redirected)
    with pytest.raises(ValueError, match="Redirected schematic sheet"):
        validation._verify_erc_sheet_revisions(revisions)


def test_capture_rejects_growth_after_size_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools.schematic import SchematicFileRevision

    root = tmp_path / "demo.kicad_sch"
    root.write_text("(kicad_sch)", encoding="utf-8")
    original = SchematicFileRevision.capture
    monkeypatch.setattr(schematic_transfer, "_MAX_ERC_SHEET_BYTES", 64)

    def growing(path: Path) -> SchematicFileRevision:
        path.write_bytes(path.read_bytes() + b" " * 64)
        return original(path)

    monkeypatch.setattr(SchematicFileRevision, "capture", growing)
    with pytest.raises(ValueError, match="size limit"):
        validation._capture_erc_sheet_revisions(root)
