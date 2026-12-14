"""Native comparison of saved routing dimensions with an independent fab profile."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from kicad_mcp.config import reset_config
from kicad_mcp.server import build_server
from tests.conftest import call_tool_text
from tests.integration.test_kicad_cli_smoke import _run_kicad_cli


@pytest.mark.anyio
@pytest.mark.slow
@pytest.mark.mcp_mode("write")
@pytest.mark.parametrize(("width", "drill", "below"), [(0.20, 0.30, False), (0.10, 0.20, True)])
async def test_native_headless_routing_dfm_independent_of_project_thresholds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, width: float, drill: float, below: bool
) -> None:
    cli = shutil.which("kicad-cli")
    if cli is None:
        pytest.skip("Native CLI required")
    executable = Path(cli)
    if not _run_kicad_cli(executable, "version").stdout.strip().startswith("10."):
        pytest.skip("Native acceptance uses KiCad 10")
    for key, value in {
        "KICAD_CONFIG_HOME": str(tmp_path / "config"),
        "KICAD_DOCUMENTS_HOME": str(tmp_path / "documents"),
        "KICAD_MCP_KICAD_CLI": str(executable),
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
        {"path": str(tmp_path), "name": "dfm", "confirm_overwrite": False},
    )
    project = tmp_path / "dfm"
    board = project / "dfm.kicad_pcb"
    settings = project / "dfm.kicad_pro"
    # Deliberately distinct project constraints on an owned, disposable fixture.
    # Never change the actual manufacturer's profile or bypass a project gate.
    config = json.loads(settings.read_text(encoding="utf-8"))
    config["board"]["design_settings"]["rules"].update(
        {"min_track_width": 0.08, "min_through_hole_diameter": 0.15}
    )
    settings.write_text(json.dumps(config), encoding="utf-8")
    board.write_text(
        f"""(kicad_pcb (version 20250216) (generator "pytest")
        (layers (0 "F.Cu" signal) (31 "B.Cu" signal))
        (gr_rect (start 0 0) (end 50 40) (stroke (width 0.05) (type solid))
         (fill no) (layer "Edge.Cuts"))
        (net 1 "TEST")
        (segment (start 10 10) (end 20 10) (width {width}) (layer "F.Cu") (net 1))
        (via (at 20 10) (size 0.60) (drill {drill}) (layers "F.Cu" "B.Cu") (net 1))
        (arc (start 20 10) (mid 25 12) (end 30 10) (width {width}) (layer "B.Cu") (net 1)))""",
        encoding="utf-8",
    )
    original = (board.read_bytes(), settings.read_bytes())
    report = project / "native.json"
    result = _run_kicad_cli(
        executable,
        "pcb",
        "drc",
        "--format",
        "json",
        "--severity-all",
        "-o",
        str(report),
        str(board),
    )
    assert result.returncode == 0, result.stderr
    violations = json.loads(report.read_text(encoding="utf-8"))["violations"]
    assert not any(v["type"] in {"track_width", "drill_out_of_range"} for v in violations)
    output = json.loads(await call_tool_text(server, "dfm_run_manufacturer_check", {}))
    text = output["text"]
    assert ("FAIL: Saved PCB nominal trace width" in text) is below
    assert ("FAIL: Saved PCB nominal through-via drill" in text) is below
    assert (
        "Partial saved routing preflight: 2 traces measured, 0 unmeasured; 1 through-vias measured"
        in text
    )
    assert "live IPC unavailable" in text
    assert "Manual review:" in text
    assert "PASS: Saved PCB nominal" not in text
    assert (board.read_bytes(), settings.read_bytes()) == original
