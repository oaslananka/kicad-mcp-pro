"""Compare full and bounded real native validation results."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from kicad_mcp.config import get_config, reset_config
from kicad_mcp.server import build_server
from kicad_mcp.tools import validation
from kicad_mcp.tools.schematic import _symbol_library_file
from tests.conftest import call_tool_text
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli


@pytest.mark.anyio
@pytest.mark.slow
@pytest.mark.mcp_mode("write")
async def test_native_bounded_validation_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = shutil.which("kicad-cli")
    if cli is None or _symbol_library_file("Device") is None:
        pytest.skip("Native KiCad CLI and Device library required")
    if not _run_kicad_cli(Path(cli), "version").stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    for key, value in {
        "KICAD_CONFIG_HOME": str(tmp_path / "config"),
        "KICAD_DOCUMENTS_HOME": str(tmp_path / "documents"),
        "KICAD_MCP_KICAD_CLI": cli,
        "KICAD_MCP_KICAD_SOCKET_PATH": str(tmp_path / "unbound.sock"),
        "KICAD_MCP_WORKSPACE_ROOT": str(tmp_path),
        "KICAD_MCP_TELEMETRY_ENABLED": "false",
        "KICAD_MCP_HEADLESS": "true",
    }.items():
        monkeypatch.setenv(key, value)
    reset_config()
    server = build_server("full")
    assert "Created project" in await call_tool_text(
        server,
        "kicad_create_new_project",
        {"path": str(tmp_path), "name": "reports", "confirm_overwrite": False},
    )
    project = tmp_path / "reports"
    pcb, sch = project / "reports.kicad_pcb", project / "reports.kicad_sch"
    footprints = []
    for i in range(100):
        x, y = 10 + (i % 10) * 8, 10 + (i // 10) * 8
        footprints.append(
            f"""(footprint "Test:R" (layer "F.Cu") (at {x} {y})
            (property "Reference" "R{i + 1}" (at 0 -2) (layer "F.SilkS"))
            (property "Value" "test" (at 0 2) (layer "F.Fab"))
            (fp_rect (start -1 -1) (end 1 1) (stroke (width 0.05) (type solid))
                (fill no) (layer "F.CrtYd"))
            (pad "1" smd rect (at 0 0) (size 0.5 0.5)
                (layers "F.Cu" "F.Mask" "F.Paste")))"""
        )
    pcb.write_text(
        '(kicad_pcb (version 20250216) (generator "pytest") '
        "(gr_rect (start 0 0) (end 100 100) (stroke (width 0.05) (type solid)) "
        '(fill no) (layer "Edge.Cuts"))' + "\n".join(footprints) + ")",
        encoding="utf-8",
    )
    symbols = [
        {
            "library": "Device",
            "symbol_name": "R",
            "reference": f"R{i + 1}",
            "value": "10k",
            "x_mm": 30 + (i % 10) * 15.24,
            "y_mm": 30 + (i // 10) * 15.24,
        }
        for i in range(60)
    ]
    result = await call_tool_text(
        server, "sch_build_circuit", {"symbols": symbols, "auto_layout": False}
    )
    assert "schematic was updated" in result
    source = pcb.read_bytes(), sch.read_bytes()
    for kind in ("drc", "erc"):
        full_text = await call_tool_text(server, f"run_{kind}", {"save_report": True})
        full = json.loads(full_text)
        assert len(full["findings"]) >= 50
        assert full["verdict"] != "PASS"
        for limit in (0, 5, 20):
            view_text = await call_tool_text(
                server, f"run_{kind}", {"save_report": True, "detail_limit": limit}
            )
            view = json.loads(view_text)
            meta = view["metadata"]
            assert view["verdict"] == full["verdict"]
            assert view["severity"] == full["severity"]
            assert view["failure_mode"] == full["failure_mode"]
            assert meta["total_findings"] == len(full["findings"])
            assert meta["returned_findings"] == len(view["findings"]) == limit
            assert meta["omitted_findings"] == len(full["findings"]) - limit
            path = Path(meta["report_path"])
            assert path.parent == project / "output"
            raw = json.loads(path.read_text(encoding="utf-8"))
            digest = hashlib.sha256(
                json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            assert digest == meta["report_content_sha256"]
            assert len(view_text.encode()) < len(full_text.encode()) / 4
            print(
                f"MEASURE {kind} {limit}: full={len(full_text.encode())} "
                f"bounded={len(view_text.encode())} total={meta['total_findings']}"
            )
            assert (pcb.read_bytes(), sch.read_bytes()) == source

        await _check_continuation(server, kind, view, raw, path, project, monkeypatch)
        assert (pcb.read_bytes(), sch.read_bytes()) == source


async def _check_continuation(
    server,
    kind: str,
    view: dict,
    raw: dict,
    path: Path,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    meta = view["metadata"]
    token = meta["report_token"]
    offset = meta["next_offset"]
    assert offset == 20
    build = validation._erc_report_payload if kind == "erc" else validation._drc_report_payload
    full = build(path, raw, None, save_report=True)
    args = {"detail_limit": 5, "detail_offset": offset, "report_token": token}
    tool = f"run_{kind}"
    with monkeypatch.context() as patch:

        def no_native(_name: str):
            pytest.fail("Continuation must not launch another native check")

        patch.setattr(validation, f"_run_{kind}_report", no_native)
        page = json.loads(await call_tool_text(server, tool, args))
        assert page["verdict"] == full.verdict
        assert page["metadata"]["next_offset"] == 25
        assert [f["id"] for f in page["findings"]] == [f.id for f in full.findings[20:25]]
        last = json.loads(
            await call_tool_text(server, tool, {**args, "detail_offset": len(full.findings) - 1})
        )
        assert last["metadata"]["returned_findings"] == 1
        assert last["metadata"]["next_offset"] is None
        for bad in (
            {**args, "report_token": "0" * 32},
            {**args, "detail_offset": len(full.findings)},
            {"detail_limit": 5, "detail_offset": 1},
            {**args, "detail_limit": 0},
            {**args, "detail_limit": 21},
        ):
            result = await server.call_tool(tool, bad)
            assert result.is_error
        old = path.read_bytes()
        path.write_text(json.dumps({**raw, "date": "changed"}), encoding="utf-8")
        try:
            assert (await server.call_tool(tool, args)).is_error
        finally:
            path.write_bytes(old)
        source = project / ("reports.kicad_sch" if kind == "erc" else "reports.kicad_pcb")
        old = source.read_bytes()
        source.write_bytes(old + b"\n")
        try:
            assert (await server.call_tool(tool, args)).is_error
        finally:
            source.write_bytes(old)
        other = project.parent / f"other-{kind}"
        shutil.copytree(project, other)
        cfg = get_config()
        cfg.apply_project(
            other,
            project_file=other / "reports.kicad_pro",
            pcb_file=other / "reports.kicad_pcb",
            sch_file=other / "reports.kicad_sch",
        )
        try:
            assert (await server.call_tool(tool, args)).is_error
        finally:
            cfg.apply_project(
                project,
                project_file=project / "reports.kicad_pro",
                pcb_file=project / "reports.kicad_pcb",
                sch_file=project / "reports.kicad_sch",
            )
