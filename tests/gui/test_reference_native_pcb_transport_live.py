"""Opt-in private native transport regression; never runs or scores an agent.

Run from a clean Linux checkout and its pinned .venv:
KICAD_MCP_NATIVE_REFERENCE_TRANSPORT=1 KICAD_MCP_NATIVE_REFERENCE_REVISION=<SHA>
    .venv/bin/python -m pytest -q tests/gui/test_reference_native_pcb_transport_live.py
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
from pathlib import Path

import pytest

from kicad_mcp.models.contract_verifier import extract_balanced_block
from scripts import qualify_reference_native_gui as launcher
from scripts.reference_native_pcb_handoff import read_project_snapshot
from scripts.reference_native_pcb_transport import (
    _NATIVE_TOOLS,
    _session_root_identity,
    verify_session_evidence,
)
from tests.integration.test_native_voltage_sense_decoupling import _embedded_symbol

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "tests/fixtures/native_hierarchy"
_NATIVE_READ = """
import json, pcbnew, sys
board = pcbnew.LoadBoard(sys.argv[1])
print(json.dumps({
    "footprints": sorted([[f.GetReference(), int(f.GetPosition().x),
                          int(f.GetPosition().y), f.GetOrientationDegrees(),
                          sorted([[p.GetNumber(), p.GetNetname(), int(p.GetPosition().x),
                                   int(p.GetPosition().y)] for p in f.Pads()])]
                         for f in board.GetFootprints()]),
    "outline": [[int(d.GetStart().x), int(d.GetStart().y),
                 int(d.GetEnd().x), int(d.GetEnd().y)]
                for d in board.GetDrawings() if d.GetLayer() == pcbnew.Edge_Cuts],
    "zones": sorted([[z.GetZoneName(), z.GetNetname(), z.GetLayerName(),
                      z.IsFilled(), z.HasFilledPolysForLayer(z.GetLayer()),
                      z.GetFilledPolysList(z.GetLayer()).OutlineCount()]
                     for z in board.Zones()]),
    "tracks": sorted([[t.GetNetname(), int(t.GetStart().x), int(t.GetStart().y),
                       int(t.GetEnd().x), int(t.GetEnd().y), int(t.GetWidth())]
                      for t in board.GetTracks()]),
}))
"""


def _native_env(profile: Path) -> dict[str, str]:
    return {
        "PATH": launcher._SYSTEM_PATH,
        "LANG": launcher._SYSTEM_LANG,
        "HOME": str(profile / "home"),
        "KICAD_CONFIG_HOME": str(profile / "config"),
        "KICAD_DOCUMENTS_HOME": str(profile / "docs"),
        "XDG_CONFIG_HOME": str(profile / "config"),
    }


def _native_board_command(code: str, board: Path, profile: Path) -> str:
    return subprocess.run(  # nosec B603
        ["/usr/bin/python3", "-I", "-c", code, str(board)],
        cwd=profile,
        env=_native_env(profile),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout


def _prepare(source: Path, profile: Path) -> None:
    launcher._prepare(_ROOT, profile, prepare_fixture=False)
    shutil.copyfile(_FIXTURE / "main.kicad_sch", source / "main.kicad_sch")
    child = (_FIXTURE / "child.kicad_sch").read_text(encoding="utf-8")
    start = child.index('(symbol "Device:R"')
    old = extract_balanced_block(child, start)
    stock = _embedded_symbol(Path("/usr/share/kicad/symbols/Device.kicad_sym"), "R", "Device:R")
    child = child[:start] + stock + child[start + len(old) :]
    (source / "child.kicad_sch").write_text(
        child.replace(
            '(property "Footprint" "" (at 50.8 50.8 0)',
            '(property "Footprint" "Resistor_SMD:R_0805_2012Metric" (at 50.8 50.8 0)',
        )
        .replace("VCC", "TEST_A")
        .replace("GND", "TEST_B"),
        encoding="utf-8",
    )
    subprocess.run(  # nosec B603
        ["/usr/bin/kicad-cli", "sch", "upgrade", "--force", str(source / "main.kicad_sch")],
        cwd=profile,
        env=_native_env(profile),
        capture_output=True,
        check=True,
        timeout=30,
    )
    _native_board_command(
        "import pcbnew,sys; assert pcbnew.SaveBoard(sys.argv[1],pcbnew.BOARD())",
        source / "main.kicad_pcb",
        profile,
    )
    # Native KiCad 10.0.8-generated default fixture settings; no user data.
    shutil.copyfile(_FIXTURE / "pcb-transport-settings.json", source / "main.kicad_pro")


@pytest.mark.skipif(
    sys.platform != "linux" or os.environ.get("KICAD_MCP_NATIVE_REFERENCE_TRANSPORT") != "1",
    reason="explicit Linux private native reference transport acceptance required",
)
@pytest.mark.asyncio
@pytest.mark.parametrize("rules_mode", ["default", "pinned", "invalid", "zones"])
async def test_private_reference_transport_layout_and_retention(
    tmp_path: Path, rules_mode: str
) -> None:
    pinned_rules = rules_mode in {"pinned", "invalid"}
    invalid_rules = rules_mode == "invalid"
    zones = rules_mode == "zones"
    revision = os.environ.get("KICAD_MCP_NATIVE_REFERENCE_REVISION", "")
    assert launcher._source_clean(_ROOT, revision)
    temp = launcher._system_temp_root()
    profile = tmp_path / "profile"
    profile.mkdir(mode=0o700)
    with (
        tempfile.TemporaryDirectory(prefix="reference-native-input-", dir=temp) as folder,
        tempfile.TemporaryDirectory(prefix="kicad-reference-session-", dir=temp) as session,
    ):
        source = Path(folder)
        evidence_root = Path(session)
        identity = _session_root_identity(evidence_root, temp, empty=True)
        _prepare(source, profile)
        if pinned_rules:
            (source / "main.kicad_dru").write_text(
                "(version 1)\n"
                '(rule "Board minimum track width"\n'
                "  (condition \"A.Type == 'track'\")\n"
                + (
                    "  (constraint track_width (min BAD)))\n"
                    if invalid_rules
                    else "  (constraint track_width (min 0.4000mm) (opt 0.4000mm)))\n"
                ),
                encoding="utf-8",
            )
        snapshot = read_project_snapshot(source)
        stderr = tmp_path / "transport.stderr"
        # The exact checkout and interpreter are verified before starting the
        # fixed launcher module. Neither fixture data nor the revision chooses
        # an executable or a shell command.
        launcher._reviewed_inputs(_ROOT, revision)
        with stderr.open("wb") as err:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "scripts.reference_native_pcb_transport",
                "--approved-source-revision",
                revision,
                "--retain-evidence",
                "--fixture-project-dir",
                str(source),
                "--approved-project-digest",
                snapshot.digest,
                "--session-evidence-root",
                str(evidence_root),
                cwd=_ROOT,
                env={
                    "PATH": launcher._SYSTEM_PATH,
                    "LANG": launcher._SYSTEM_LANG,
                    "HOME": str(Path.home()),
                },
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=err,
            )
            assert proc.stdin is not None and proc.stdout is not None
            sequence = 0

            async def rpc(
                method: str, params: dict[str, object], *, notify: bool = False
            ) -> object:
                nonlocal sequence
                sequence += 1
                request: dict[str, object] = {"jsonrpc": "2.0", "method": method, "params": params}
                if not notify:
                    request["id"] = sequence
                proc.stdin.write((json.dumps(request) + "\n").encode())
                await proc.stdin.drain()
                if notify:
                    return None
                while True:
                    line = await asyncio.wait_for(proc.stdout.readline(), 50)
                    assert line, stderr.read_text(encoding="utf-8")[-2000:]
                    response = json.loads(line)
                    if response.get("id") == sequence:
                        assert "error" not in response, response
                        return response["result"]

            async def call(name: str, args: dict[str, object], *, denied: bool = False) -> object:
                result = await rpc("tools/call", {"name": name, "arguments": args})
                assert isinstance(result, dict) and bool(result.get("isError")) == denied, result
                return result

            try:
                await rpc(
                    "initialize",
                    {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "clientInfo": {"name": "native-reference-regression", "version": "1"},
                    },
                )
                await rpc("notifications/initialized", {}, notify=True)
                inventory = await rpc("tools/list", {})
                assert isinstance(inventory, dict)
                assert {tool["name"] for tool in inventory["tools"]} == _NATIVE_TOOLS | {"run_drc"}
                await call("run_drc", {}, denied=True)
                await call("pcb_sync_from_schematic", {}, denied=True)
                await call("pcb_set_design_rules", {"min_trace_width_mm": 0.2}, denied=True)
                for name in ("pcb_move_component", "pcb_place_component"):
                    missing = await call(
                        name, {"reference": "NO_SUCH_REF", "x_mm": 20, "y_mm": 20}, denied=True
                    )
                    assert "was not found" in str(missing)

                await call(
                    "pcb_set_board_outline",
                    {"width_mm": 40, "height_mm": 25, "origin_x_mm": 10, "origin_y_mm": 10},
                )
                result = await call("pcb_set_board_outline", {"width_mm": 55, "height_mm": 30})
                assert "unchanged" in str(result).lower()
                await call(
                    "pcb_place_component",
                    {"reference": "R1", "x_mm": 20, "y_mm": 20, "rotation_deg": 90},
                )
                await call(
                    "pcb_move_component",
                    {"reference": "R2", "x_mm": 35, "y_mm": 20, "rotation_deg": 0},
                )
                await call(
                    "pcb_add_tracks_bulk",
                    {
                        "tracks": [
                            {"x1": 20, "y1": 20.9125, "x2": 30, "y2": 20.9125, "net": "TEST_A"},
                            {"x1": 30, "y1": 20.9125, "x2": 34.0875, "y2": 20, "net": "TEST_A"},
                        ]
                    },
                )
                await call("pcb_save", {})
                first_drc = await call("run_drc", {"save_report": True}, denied=invalid_rules)
                assert isinstance(first_drc, dict)
                if invalid_rules:
                    assert "Native custom rule loading could not be verified" in str(first_drc)
                else:
                    assert first_drc["structuredContent"]["verdict"] == "FAIL"
                    assert first_drc["structuredContent"]["metadata"]["unconnected_items"] == 1
                await call(
                    "pcb_add_track",
                    {
                        "x1_mm": 21,
                        "y1_mm": 25,
                        "x2_mm": 24,
                        "y2_mm": 25,
                        "width_mm": 0.25,
                        "layer": "F_Cu",
                    },
                )
                await call("run_drc", {}, denied=True)
                await call("pcb_revert", {})
                await call("pcb_begin_commit", {})
                await call("run_drc", {}, denied=True)
                await call("pcb_drop_commit", {})
                await call("pcb_revert", {})
                final_drc = await call("run_drc", {"save_report": True}, denied=invalid_rules)
                assert isinstance(final_drc, dict)
                if invalid_rules:
                    assert "Native custom rule loading could not be verified" in str(final_drc)
                else:
                    assert final_drc["structuredContent"]["verdict"] == "FAIL"
                    assert final_drc["structuredContent"]["metadata"]["unconnected_items"] == 1
                if zones:
                    zone_args = {
                        "net_name": "TEST_B",
                        "layer": "F_Cu",
                        "corners": [
                            {"x_mm": 12, "y_mm": 12},
                            {"x_mm": 48, "y_mm": 12},
                            {"x_mm": 48, "y_mm": 33},
                            {"x_mm": 12, "y_mm": 33},
                        ],
                        "name": "REFERENCE_TEST_B",
                        "thermal_relief": False,
                    }
                    await call("pcb_add_copper_zone", zone_args)
                    await call("run_drc", {}, denied=True)
                    await call("pcb_refill_zones", {})
                    await call("run_drc", {}, denied=True)
                    await call("pcb_save", {})
                    final_drc = await call("run_drc", {"save_report": True})
                    assert final_drc["structuredContent"]["metadata"]["unconnected_items"] == 0
            finally:
                proc.stdin.close()
                await proc.stdin.wait_closed()
                try:
                    status = await asyncio.wait_for(proc.wait(), 25)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
                    raise
        assert status == 0, stderr.read_text(encoding="utf-8")[-2000:]
        output = verify_session_evidence(
            evidence_root,
            temp,
            identity,
            revision,
            snapshot,
            None if invalid_rules else final_drc["_meta"]["saved_drc"],
        )
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["source_revision"] == revision
        assert manifest["input_project_digest"] == snapshot.digest
        assert not manifest["counts_as_task_success"] and not manifest["attempt_reserved"]
        assert manifest["tool_calls"] == (24 if zones else 18)
        assert manifest["failed_calls"] == (7 if invalid_rules or zones else 5)
        retained = read_project_snapshot(output / "project")
        assert retained.digest == manifest["retained_project_digest"]
        if invalid_rules:
            assert "saved_drc" not in manifest
            assert not (output / "drc_report.json").exists()
        else:
            assert manifest["saved_drc"] == final_drc["_meta"]["saved_drc"]
            assert manifest["saved_drc"]["project_digest"] == retained.digest
            assert (
                launcher._digest(output / "drc_report.json")
                == manifest["saved_drc"]["report_sha256"]
            )
            drc_report = json.loads((output / "drc_report.json").read_text())
            assert len(drc_report["unconnected_items"]) == (0 if zones else 1)
            widths = [
                v
                for v in drc_report["violations"]
                if v["type"] == "track_width" and not v.get("excluded")
            ]
            assert len(widths) == (2 if pinned_rules else 0)
        if pinned_rules:
            assert dict(retained.files)["main.kicad_dru"] == dict(snapshot.files)["main.kicad_dru"]
            assert (
                manifest["input_project_files"]["main.kicad_dru"]
                == manifest["retained_project_files"]["main.kicad_dru"]
            )

        if not invalid_rules:
            assert drc_report == final_drc["structuredContent"]["evidence"][0]["violations"]
        assert dict(retained.manifest) == manifest["retained_project_files"]
        assert read_project_snapshot(source) == snapshot
        for name in ("main.kicad_sch", "child.kicad_sch"):
            assert dict(retained.files)[name] == dict(snapshot.files)[name]
        board = output / "project" / retained.board_name
        state = json.loads(_native_board_command(_NATIVE_READ, board, profile))
        assert state["outline"] == [[10000000, 10000000, 50000000, 35000000]]
        assert [fp[:4] for fp in state["footprints"]] == [
            ["R1", 20000000, 20000000, 90.0],
            ["R2", 35000000, 20000000, 0.0],
        ]
        assert [[p[:2] for p in fp[4]] for fp in state["footprints"]] == [
            [["1", "TEST_A"], ["2", "TEST_B"]],
            [["1", "TEST_A"], ["2", "TEST_B"]],
        ]
        if zones:
            assert len(state["zones"]) == 1
            assert state["zones"][0][:5] == ["REFERENCE_TEST_B", "TEST_B", "F.Cu", True, True]
            assert state["zones"][0][5] > 0
        else:
            assert state["zones"] == []
        assert state["tracks"] == [
            ["TEST_A", 20000000, 20912500, 30000000, 20912500, 250000],
            ["TEST_A", 30000000, 20912500, 34087500, 20000000, 250000],
        ]
        assert launcher._digest(output / "ops-mcp-trace.jsonl") == manifest["trace_sha256"]
        events = [
            json.loads(line) for line in (output / "ops-mcp-trace.jsonl").read_text().splitlines()
        ]
        assert len(events) == (48 if zones else 36)
        expected_failures = (
            [
                ("run_drc", "failed"),
                ("pcb_move_component", "failed"),
                ("pcb_place_component", "failed"),
            ]
            + ([("run_drc", "failed")] if invalid_rules else [])
            + [("run_drc", "failed"), ("run_drc", "failed")]
            + ([("run_drc", "failed")] if invalid_rules else [])
            + ([("run_drc", "failed")] * 2 if zones else [])
        )
        assert [
            (event["name"], event["status"]) for event in events if event["status"] == "failed"
        ] == expected_failures
        assert (
            launcher._digest(output / "initial-handoff.xml") == manifest["initial_handoff_sha256"]
        )
        # Preserve the test's own proof under pytest's output, not an unmanaged temp directory.
        shutil.copytree(output, tmp_path / "retained")
        shutil.rmtree(output)
