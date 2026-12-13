from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp.server import build_server
from tests.conftest import call_tool_payload, call_tool_text


@pytest.mark.anyio
async def test_route_export_dsn_surfaces_manual_step_when_headless_unavailable(
    sample_project: Path,
) -> None:
    """When KiCad cannot export the DSN headlessly, the tool returns a clear human-gated
    result instead of dead-ending (work order P1-T7, K1)."""
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    payload = await call_tool_payload(server, "route_export_dsn", {})

    assert payload["ok"] is False
    assert payload["human_gate_required"] is True
    assert any("Specctra DSN" in error for error in payload["errors"])


@pytest.mark.anyio
async def test_route_import_ses_surfaces_manual_gui_step(sample_project: Path) -> None:
    """SES import never claims the board is routed; it stages and surfaces the GUI step."""
    ses = sample_project / "output" / "routing" / "board.ses"
    ses.parent.mkdir(parents=True, exist_ok=True)
    ses.write_text("ses", encoding="utf-8")
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    payload = await call_tool_payload(server, "route_import_ses", {})

    assert payload["human_gate_required"] is True
    assert payload["changed"] is False
    assert "Specctra Session" in payload["state_delta"]["summary"]


@pytest.mark.anyio
async def test_route_autoroute_freerouting_smoke_handles_large_dsn(
    sample_project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nets = "\n".join(f"  (net NET{i})" for i in range(60))
    (sample_project / "demo.dsn").write_text(f"(pcb\n{nets}\n)\n", encoding="utf-8")

    def fake_run(cmd, capture_output, text, timeout, check, **kwargs: object):
        _ = (capture_output, text, timeout, check)
        _ = kwargs
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="KiCad 10.0.1", stderr="")
        if "--help" in cmd:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout="gerbers positions ipc2581 svg dxf step render spice",
                stderr="",
            )
        ses_path = Path(cmd[cmd.index("-do") + 1])
        if "docker" in cmd[0]:
            ses_path = Path(cmd[cmd.index("-v") + 1].rsplit(":/work", 1)[0]) / ses_path
        ses_path.parent.mkdir(parents=True, exist_ok=True)
        ses_path.write_text("ses", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="pass 4\n100% routed\nok", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", fake_run)
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting._resolve_launcher",
        lambda name: str(Path.home() / "trusted-bin" / name),
    )

    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    result = await call_tool_text(
        server,
        "route_autoroute_freerouting",
        {
            "dsn_path": "output/routing/board.dsn",
            "ses_path": "output/routing/board.ses",
            "net_classes_to_ignore": ["GND"],
            "max_passes": 60,
            "thread_count": 8,
            "use_docker": True,
        },
    )

    # SES content "ses" is invalid, so headless apply falls through to the
    # manual-gui-import fallback.
    assert "headless apply failed" in result
    assert "FreeRouting produced a routed session" in result
    assert "File > Import > Specctra Session" in result
    assert (sample_project / "output" / "routing" / "board.ses").exists()
    assert "Thread count: 8" in result
    assert "Routed: 100.00%" in result
    assert "Pass count: 4" in result


@pytest.mark.anyio
async def test_route_autoroute_rejects_stale_ses_before_board_mutation(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pcb = sample_project / "demo.kicad_pcb"
    pcb.write_text('(kicad_pcb (version 20250216) (net 1 "GND"))\n', encoding="utf-8")
    original = pcb.read_bytes()
    (sample_project / "demo.dsn").write_text("(pcb (net GND))", encoding="utf-8")
    ses = sample_project / "output" / "routing" / "board.ses"
    ses.parent.mkdir(parents=True, exist_ok=True)
    previous = (
        "(session t (routes (resolution um 1) (network_out "
        "(net GND (wire (path F.Cu 250 2500 -5000 11000 -5000))))))"
    )
    ses.write_text(previous, encoding="utf-8")
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    observed: list[Path] = []

    def run(cmd, **kwargs: object):
        if "-do" in cmd:
            root = Path(cmd[cmd.index("-v") + 1].rsplit(":/work", 1)[0])
            target = root / cmd[cmd.index("-do") + 1]
            assert target != ses
            assert not target.exists()
            observed.append(target)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("kicad_mcp.utils.freerouting.subprocess.run", run)
    monkeypatch.setattr(
        "kicad_mcp.utils.freerouting._resolve_launcher",
        lambda name: str(Path.home() / "trusted-bin" / name),
    )
    result = await call_tool_payload(server, "route_autoroute_freerouting", {})

    assert result["ok"] is False
    assert result["changed"] is False
    assert "fresh nonempty SES" in " ".join(result["errors"])
    assert len(observed) == 1
    assert not observed[0].parent.exists()
    assert pcb.read_bytes() == original
    assert ses.read_text(encoding="utf-8") == previous


@pytest.mark.anyio
async def test_routing_rule_tools_write_state_and_dru_files(
    sample_project: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    monkeypatch.setattr(
        "kicad_mcp.tools.routing._list_board_net_names",
        lambda: {"USB_DP", "USB_DN", "CLK", "DATA0", "DATA1"},
    )
    monkeypatch.setattr(
        "kicad_mcp.tools.routing._current_track_length_mm",
        lambda net_name: {"CLK": 42.0, "USB_DP": 50.0, "USB_DN": 50.4}.get(net_name, 10.0),
    )

    net_class = await call_tool_text(
        server,
        "route_set_net_class_rules",
        {
            "net_class": "high_speed",
            "width_mm": 0.18,
            "clearance_mm": 0.15,
            "via_diameter_mm": 0.45,
            "via_drill_mm": 0.2,
        },
    )
    diff_pair = await call_tool_text(
        server,
        "route_differential_pair",
        {"net_p": "USB_DP", "net_n": "USB_DN", "width_mm": 0.16, "gap_mm": 0.18},
    )
    missing_pair = await call_tool_text(
        server,
        "route_differential_pair",
        {"net_p": "MISSING_P", "net_n": "MISSING_N"},
    )
    length = await call_tool_text(
        server,
        "route_tune_length",
        {"net_name": "CLK", "target_mm": 45.0, "tolerance_mm": 0.2},
    )
    missing_length = await call_tool_text(
        server,
        "tune_diff_pair_length",
        {"net_name_p": "USB_DP", "net_name_n": "NOPE", "target_length_mm": 50.0},
    )
    profile = await call_tool_text(
        server,
        "route_create_tuning_profile",
        {
            "name": "fast",
            "layer": "F.Cu",
            "trace_impedance_ohm": 90.0,
            "propagation_speed_factor": 0.6,
        },
    )
    profiles = await call_tool_text(server, "route_list_tuning_profiles", {})
    assigned = await call_tool_text(
        server,
        "route_apply_tuning_profile",
        {"net_pattern": "DATA*", "profile_name": "fast"},
    )
    missing_profile = await call_tool_text(
        server,
        "route_apply_tuning_profile",
        {"net_pattern": "DATA*", "profile_name": "slow"},
    )
    wildcard_time_domain = await call_tool_text(
        server,
        "route_tune_time_domain",
        {"net_or_group": "DATA*", "target_delay_ps": 250.0, "tolerance_ps": 15.0},
    )
    time_domain = await call_tool_text(
        server,
        "route_tune_time_domain",
        {"net_or_group": "DATA0", "target_delay_ps": 250.0, "tolerance_ps": 15.0},
    )

    dru_text = (sample_project / "demo.kicad_dru").read_text(encoding="utf-8")
    assert "Net-class routing rule" in net_class
    assert "Differential-pair routing rule" in diff_pair
    assert "Missing nets: MISSING_P, MISSING_N" in missing_pair
    assert "Delta: 3.000 mm" in length
    assert "Missing nets: NOPE" in missing_length
    assert "saved" in profile
    assert '"fast"' in profiles
    assert "assigned to 'DATA*'" in assigned
    assert "was not found" in missing_profile
    assert "constraints apply per net" in wildcard_time_domain
    assert "Time-domain tuning rule" in time_domain
    assert "A.NetName == 'DATA0'" in dru_text
    assert "A.NetName =~ 'DATA.*'" not in dru_text


@pytest.mark.anyio
async def test_route_apply_ses_applies_routing_headlessly(sample_project: Path) -> None:
    """route_apply_ses writes the routed SES into the board with no GUI step (P4-T1)."""
    pcb = sample_project / "demo.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb\n\t(version 20250216)\n\t(net 0 "")\n\t(net 1 "GND")\n)\n',
        encoding="utf-8",
    )
    ses = sample_project / "output" / "routing" / "board.ses"
    ses.parent.mkdir(parents=True, exist_ok=True)
    ses.write_text(
        "(session t.dsn (routes (resolution um 1) (network_out "
        '(net "GND" (wire (path F.Cu 250 2500 -5000 11000 -5000)) '
        '(via "Via[0-1]_600:300_um" 11000 -5000)))))',
        encoding="utf-8",
    )
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    payload = await call_tool_payload(
        server, "route_apply_ses", {"ses_path": "output/routing/board.ses"}
    )

    # Applied headlessly: changed, never a human gate.
    assert payload["changed"] is True
    assert not payload.get("human_gate_required")
    assert "headlessly" in payload["state_delta"]["summary"]

    # The routed segment + via are now in the board, mapped to net 1 (GND).
    text = pcb.read_text(encoding="utf-8")
    assert '(layer "F.Cu") (net 1)' in text
    assert "(via (at 11 5)" in text
    # The original net table is preserved (round-trip safe).
    assert '(net 1 "GND")' in text
    assert "(version 20250216)" in text


@pytest.mark.anyio
async def test_route_apply_ses_refuses_partial_net_import_without_mutating_board(
    sample_project: Path,
) -> None:
    """One foreign SES net must abort even when an earlier valid route exists."""
    from hashlib import sha256

    pcb = sample_project / "demo.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20250216) (net 1 "GND"))',
        encoding="utf-8",
    )
    original = sha256(pcb.read_bytes()).hexdigest()
    ses = sample_project / "output" / "routing" / "board.ses"
    ses.parent.mkdir(parents=True, exist_ok=True)
    ses.write_text(
        "(session t.dsn (routes (resolution um 1) (network_out "
        '(net "GND" (wire (path F.Cu 250 2500 -5000 11000 -5000))) '
        '(net "NON_EXISTENT" (wire (path F.Cu 250 3000 -5000 11000 -5000))))))',
        encoding="utf-8",
    )
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    result = await call_tool_payload(
        server, "route_apply_ses", {"ses_path": "output/routing/board.ses"}
    )

    assert result["ok"] is False
    assert result["changed"] is False
    assert "NON_EXISTENT" in " ".join(result["errors"])
    assert "No routing was applied" in " ".join(result["errors"])
    assert sha256(pcb.read_bytes()).hexdigest() == original


@pytest.mark.anyio
async def test_route_apply_ses_failed_replace_preserves_board(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure at the actual file replacement boundary must not publish staged copper."""
    pcb = sample_project / "demo.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20250216) (net 1 "GND"))\n',
        encoding="utf-8",
    )
    original = pcb.read_bytes()
    ses = sample_project / "output" / "routing" / "board.ses"
    ses.parent.mkdir(parents=True, exist_ok=True)
    ses.write_text(
        "(session t.dsn (routes (resolution um 10) (network_out "
        '(net "GND" (wire (path F.Cu 2500 25000 -50000 110000 -50000))))))',
        encoding="utf-8",
    )
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    before_entries = set(pcb.parent.iterdir())
    staged_paths: list[Path] = []
    real_replace = Path.replace

    def fail_board_replace(source: Path, target: Path) -> Path:
        if Path(target) != pcb:
            return real_replace(source, target)
        staged_paths.append(source)
        assert "(segment (start 2.5 5) (end 11 5) (width 0.25)" in source.read_text(
            encoding="utf-8"
        )
        assert pcb.read_bytes() == original
        raise OSError("simulated SES publish failure")

    monkeypatch.setattr(Path, "replace", fail_board_replace)
    result = await call_tool_payload(
        server, "route_apply_ses", {"ses_path": "output/routing/board.ses"}
    )

    assert result["ok"] is False
    assert result["changed"] is False
    assert result["state_delta"]["changed_files"] == []
    assert "simulated SES publish failure" in " ".join(result["errors"])
    assert len(staged_paths) == 1
    assert not staged_paths[0].exists()
    assert pcb.read_bytes() == original
    assert set(pcb.parent.iterdir()) == before_entries


@pytest.mark.anyio
async def test_route_apply_ses_reports_empty_session(sample_project: Path) -> None:
    """An SES with no routing fails cleanly rather than claiming a change."""
    (sample_project / "demo.kicad_pcb").write_text(
        '(kicad_pcb\n\t(net 1 "GND")\n)\n', encoding="utf-8"
    )
    ses = sample_project / "output" / "routing" / "board.ses"
    ses.parent.mkdir(parents=True, exist_ok=True)
    ses.write_text("(session t.dsn (routes (resolution um 1) (network_out)))", encoding="utf-8")
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    payload = await call_tool_payload(
        server, "route_apply_ses", {"ses_path": "output/routing/board.ses"}
    )
    assert payload["ok"] is False
    assert any("no routed segments" in error.lower() for error in payload["errors"])


@pytest.mark.anyio
async def test_generate_board_constraints_requires_reviewed_inputs(sample_project: Path) -> None:
    """Never write guessed physical rules from high-level intent alone."""
    from kicad_mcp.tools.design_intent_state import (
        InterfaceSpec,
        PowerRailSpec,
        ProjectDesignIntent,
    )
    from kicad_mcp.tools.project import _persist_project_spec

    intent = ProjectDesignIntent(
        power_rails=[
            PowerRailSpec(name="+3V3", voltage_v=3.3, current_max_a=0.5),
            PowerRailSpec(name="+12V", voltage_v=12.0, current_max_a=2.0),
        ],
        interfaces=[
            InterfaceSpec(
                kind="usb2",
                net_prefix="USB_",
                differential=True,
                impedance_target_ohm=90.0,
                diff_skew_max_ps=5.0,
            ),
        ],
    )
    _persist_project_spec(intent)

    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    rules = sample_project / "demo.kicad_dru"
    before = rules.read_bytes()
    payload = await call_tool_payload(server, "generate_board_constraints", {})

    assert payload["ok"] is False
    assert payload["changed"] is False
    assert payload["artifacts"] == []
    assert "reviewed" in " ".join(payload["errors"]).lower()
    assert rules.read_bytes() == before


@pytest.mark.anyio
async def test_generate_board_constraints_empty_intent(sample_project: Path) -> None:
    """Without a saved design intent, generate_board_constraints fails gracefully."""
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    payload = await call_tool_payload(server, "generate_board_constraints", {})

    assert payload["ok"] is False
    assert any("import_design_spec" in error.lower() for error in payload["errors"])


@pytest.mark.anyio
async def test_route_apply_ses_writes_named_nets_for_kicad10(
    sample_project: Path,
) -> None:
    """Modern boards keep their named-net encoding through headless SES import."""
    pcb = sample_project / "demo.kicad_pcb"
    pcb.write_text(
        "(kicad_pcb\n(version 20250316)\n"
        '(footprint "Example" (pad "1" smd rect (at 0 0) (size 1 1) '
        '(layers "F.Cu") (net "GND")))\n)\n',
        encoding="utf-8",
    )
    ses = sample_project / "output" / "routing" / "board.ses"
    ses.parent.mkdir(parents=True, exist_ok=True)
    ses.write_text(
        "(session t.dsn (routes (resolution um 1) (network_out "
        '(net "GND" (wire (path F.Cu 250 2500 -5000 11000 -5000)) '
        '(via "Via[0-1]_600:300_um" 11000 -5000)))))',
        encoding="utf-8",
    )
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})

    result = await call_tool_payload(
        server, "route_apply_ses", {"ses_path": "output/routing/board.ses"}
    )
    assert result["ok"], result
    assert result["changed"], result
    text = pcb.read_text(encoding="utf-8")
    assert '(layer "F.Cu") (net "GND")' in text
    assert "(net 1)" not in text
    assert "(via (at 11 5)" in text


@pytest.mark.anyio
async def test_generate_reviewed_rail_constraints_on_exact_saved_board(
    sample_project: Path,
) -> None:
    from kicad_mcp.tools.design_intent_state import PowerRailSpec, ProjectDesignIntent
    from kicad_mcp.tools.project import _persist_project_spec

    pcb = sample_project / "demo.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20260206) (layers (0 "F.Cu" signal) '
        '(4 "In1.Cu" signal) (2 "B.Cu" signal)) '
        '(segment (net "+5V")) (segment (net "OTHER")))',
        encoding="utf-8",
    )
    digest = hashlib.sha256(pcb.read_bytes()).hexdigest()
    rules = sample_project / "demo.kicad_dru"
    original = (
        "(version 1)\n# Keep this manual comment\n"
        '(rule "Manual" (constraint clearance (min 0.2mm)))\n'
    )
    rules.write_text(original, encoding="utf-8")
    unrelated = sample_project / "aaa.kicad_dru"
    unrelated.write_text("(version 1)\n", encoding="utf-8")
    unrelated_before = unrelated.read_bytes()
    _persist_project_spec(
        ProjectDesignIntent(power_rails=[PowerRailSpec(name="+5V", voltage_v=5, current_max_a=0.5)])
    )
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    before_preview = rules.read_bytes()
    preview = await call_tool_payload(server, "generate_board_constraints", {})
    assert preview["ok"] is False
    assert preview["changed"] is False
    facts = preview["extra"]["saved_board"]
    assert facts["sha256"] == digest
    assert facts["net_names"] == ["+5V", "OTHER"]
    assert facts["copper_layers"] == ["B.Cu", "F.Cu", "In1.Cu"]
    assert rules.read_bytes() == before_preview
    args = {
        "board_sha256": digest,
        "reviewed_rails": [
            {
                "net_name": "+5V",
                "layer": "In1.Cu",
                "copper_thickness_mm": 0.035,
                "max_temp_rise_c": 10,
                "fabrication_min_width_mm": 0.15,
            }
        ],
    }
    result = await call_tool_payload(server, "generate_board_constraints", args)
    assert result["ok"] is True, result
    assert result["changed"] is True
    content = rules.read_text(encoding="utf-8")
    assert content.startswith(original)
    assert "A.NetName == '+5V' && A.Layer == 'In1.Cu'" in content
    assert "(min 0.3004mm)" in content
    assert "via_diameter" not in content
    assert "impedance" not in content
    assert unrelated.read_bytes() == unrelated_before
    assert hashlib.sha256(pcb.read_bytes()).hexdigest() == digest
    before = rules.read_bytes()
    again = await call_tool_payload(server, "generate_board_constraints", args)
    assert again["ok"] is True
    assert again["changed"] is False
    assert rules.read_bytes() == before

    for bad in [
        {**args, "board_sha256": "0" * 64},
        {**args, "reviewed_rails": [dict(args["reviewed_rails"][0], net_name="OTHER")]},
        {**args, "reviewed_rails": [dict(args["reviewed_rails"][0], layer="In2.Cu")]},
        {**args, "reviewed_rails": args["reviewed_rails"] * 2},
        {**args, "reviewed_rails": [dict(args["reviewed_rails"][0], copper_thickness_mm=0.070)]},
    ]:
        failed = await call_tool_payload(server, "generate_board_constraints", bad)
        assert failed["ok"] is False, failed
        assert failed["changed"] is False
        assert rules.read_bytes() == before
