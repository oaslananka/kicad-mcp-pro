"""Saved-source consistency across actual registered project gate calls."""

from pathlib import Path

import pytest

from kicad_mcp.server import build_server
from kicad_mcp.tools import validation
from kicad_mcp.validation.gates import GateOutcome
from tests.conftest import call_tool_payload


@pytest.mark.anyio
@pytest.mark.parametrize(
    "tool", ["project_quality_gate_report", "project_professional_release_gate"]
)
@pytest.mark.parametrize(
    "change",
    [
        "none",
        "schematic",
        "nested",
        "board",
        "project",
        "rules",
        "new-sheet",
        "new-rules",
        "deleted-board",
        "replaced-board",
    ],
)
async def test_project_gate_rejects_mixed_saved_revisions(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch, tool: str, change: str
) -> None:
    root = sample_project / "demo.kicad_sch"
    nested = sample_project / "nested"
    nested.mkdir()
    child = nested / "child.kicad_sch"
    child.write_bytes(root.read_bytes())
    root.write_text(
        root.read_text(encoding="utf-8").rstrip()[:-1]
        + '\n(sheet (property "Sheetfile" "nested/child.kicad_sch"))\n)\n',
        encoding="utf-8",
    )
    paths = {
        "schematic": root,
        "nested": child,
        "board": sample_project / "demo.kicad_pcb",
        "project": sample_project / "demo.kicad_pro",
        "rules": sample_project / "demo.kicad_dru",
        "new-sheet": sample_project / "new.kicad_sch",
        "new-rules": sample_project / "new.kicad_dru",
    }
    server = build_server("full")
    await call_tool_payload(server, "kicad_set_project", {"project_dir": str(sample_project)})
    monkeypatch.setattr(validation, "_is_project_empty", lambda: False)
    names = (
        "_evaluate_schematic_gate",
        "_evaluate_schematic_connectivity_gate",
        "_evaluate_pre_sync_gate",
        "_evaluate_schematic_cosmetics_gate",
        "_evaluate_pcb_placement_gate",
        "_evaluate_pcb_transfer_gate",
        "_evaluate_manufacturing_gate",
        "_footprint_parity_outcome",
        "_evaluate_stackup_consistency_gate",
        "_evaluate_route_corner_style_gate",
    )
    for name in names:
        monkeypatch.setattr(
            validation,
            name,
            lambda **kwargs: GateOutcome(name="Verified gate", status="PASS", summary="Verified"),
        )

    def pcb_gate() -> GateOutcome:
        if change == "deleted-board":
            paths["board"].unlink()
        elif change == "replaced-board":
            target = paths["board"]
            replacement = target.with_suffix(".replacement")
            replacement.write_bytes(target.read_bytes())
            replacement.replace(target)
        elif change != "none":
            target = paths[change]
            target.write_bytes(target.read_bytes() + b"\n" if target.exists() else b"(kicad_sch)\n")
        return GateOutcome(name="PCB", status="PASS", summary="Verified")

    monkeypatch.setattr(validation, "_evaluate_pcb_gate", pcb_gate)
    result = await call_tool_payload(server, tool, {})
    assert isinstance(result, dict)
    status = (
        result["status"] if tool == "project_quality_gate_report" else result["metadata"]["status"]
    )
    assert status == ("PASS" if change == "none" else "BLOCKED")
    if change != "none":
        assert "retry" in result["text"].lower()


@pytest.mark.anyio
async def test_project_gate_reuses_parse_only_for_one_revision(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import schematic

    root = sample_project / "demo.kicad_sch"
    server = build_server("full")
    await call_tool_payload(server, "kicad_set_project", {"project_dir": str(sample_project)})
    monkeypatch.setattr(validation, "_is_project_empty", lambda: False)
    calls: list[bytes] = []

    class Backend:
        def parse_schematic_file(self, path: Path) -> dict:
            calls.append(path.read_bytes())
            return {"symbols": [{"reference": "R1"}]}

    monkeypatch.setattr(schematic, "get_schematic_backend", Backend)

    def gate() -> GateOutcome:
        data = schematic.parse_schematic_file(root)
        assert data["symbols"][0]["reference"] == "R1"
        data["symbols"][0]["reference"] = "MUTATED COPY"
        return GateOutcome(name="Verified gate", status="PASS", summary="Verified")

    for name in (
        "_evaluate_schematic_gate",
        "_evaluate_schematic_connectivity_gate",
        "_evaluate_pre_sync_gate",
        "_evaluate_schematic_cosmetics_gate",
        "_evaluate_pcb_gate",
        "_evaluate_pcb_placement_gate",
        "_evaluate_pcb_transfer_gate",
        "_footprint_parity_outcome",
    ):
        monkeypatch.setattr(validation, name, gate)
    monkeypatch.setattr(validation, "_evaluate_manufacturing_gate", lambda **kwargs: gate())
    first = await call_tool_payload(server, "project_quality_gate_report", {})
    assert isinstance(first, dict) and first["status"] == "PASS"
    assert calls == [root.read_bytes()]
    root.write_bytes(root.read_bytes() + b"\n")
    second = await call_tool_payload(server, "project_quality_gate_report", {})
    assert isinstance(second, dict) and second["status"] == "PASS"
    assert len(calls) == 2 and calls[0] != calls[1]
    schematic.parse_schematic_file(root)
    assert len(calls) == 3


def test_scoped_parse_refuses_edit_and_clears_after_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import schematic

    root = tmp_path / "demo.kicad_sch"
    root.write_bytes(b"(kicad_sch)")
    calls = []

    class Backend:
        def parse_schematic_file(self, path: Path) -> dict:
            calls.append(path.read_bytes())
            return {"symbols": []}

    monkeypatch.setattr(schematic, "get_schematic_backend", Backend)
    revision = schematic.SchematicFileRevision.capture(root)
    with (
        pytest.raises(schematic.SchematicChangedDuringAnalysisError),
        schematic.reuse_checked_schematic_parses([revision]),
    ):
        schematic.parse_schematic_file(root)
        root.write_bytes(b"(kicad_sch)\n")
        schematic.parse_schematic_file(root)
    schematic.parse_schematic_file(root)
    assert calls == [b"(kicad_sch)", b"(kicad_sch)\n"]


def test_file_stamp_observes_missing_invalid_and_changed_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "board.kicad_pcb"
    assert validation._saved_file_stamp(path) is None
    path.mkdir()
    with pytest.raises(ValueError, match="regular file"):
        validation._saved_file_stamp(path)
    path.rmdir()
    path.write_bytes(b"(kicad_pcb)")
    original_digest = validation.hashlib.file_digest

    def digest_and_edit(stream, algorithm):
        digest = original_digest(stream, algorithm)
        path.write_bytes(b"(kicad_pcb)\n")
        return digest

    monkeypatch.setattr(validation.hashlib, "file_digest", digest_and_edit)
    with pytest.raises(ValueError, match="changed during analysis"):
        validation._saved_file_stamp(path)


def test_project_gate_blocks_invalid_hierarchy_before_evaluation(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config

    root = sample_project / "demo.kicad_sch"
    root.write_text(
        '(kicad_sch (sheet (property "Sheetfile" "missing.kicad_sch")))', encoding="utf-8"
    )
    cfg = get_config()
    assert cfg.sch_file == root

    def unexpected():
        pytest.fail("Gate must not run on unavailable hierarchy evidence")

    result = validation._run_consistent_project_gates(unexpected)
    assert len(result) == 1 and result[0].status == "BLOCKED"
    assert result[0].name == "Project revision"
