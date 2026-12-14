"""Opt-in real KiCad CLI/SWIG routing DRC acceptance on a disposable fixture."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from kicad_mcp.discovery import discover_kicad_cli
from kicad_mcp.pcb.route_drc_preflight import RoutePreflightError, run_route_drc_preflight
from kicad_mcp.routing.differential_pair_rules import build_differential_pair_rule
from kicad_mcp.routing.manual_tracks import TrackSpec

pytestmark = pytest.mark.skipif(
    os.environ.get("KICAD_MCP_RUN_ROUTING_NATIVE_PREFLIGHT") != "1",
    reason="Only run on an authorized KiCad host with native PCB Python and CLI",
)


@pytest.fixture(scope="module")
def native_toolchain() -> tuple[Path, Path]:
    """Select the installed CLI and its adjacent native Python, not the test venv."""
    if sys.platform == "win32":
        python_name = "python.exe"
    elif sys.platform.startswith("linux"):
        python_name = "python3"
    else:
        pytest.skip("Native routing Python test paths are qualified on Linux and Windows only")
    cli = discover_kicad_cli(allow_ipc=False)
    if not cli.is_absolute() or not cli.is_file():
        pytest.skip("Installed KiCad CLI unavailable")
    cli = cli.resolve(strict=True)
    python = cli.parent / python_name
    if not python.is_file():
        pytest.skip("Adjacent native KiCad Python unavailable")
    native = python.resolve(strict=True)
    if native.parent != cli.parent:
        pytest.skip("Native Python resolves outside the selected installation directory")
    return cli, native


_NATIVE_NORMALIZE = """
import pcbnew
import sys
board = pcbnew.LoadBoard(sys.argv[1])
assert board is not None
pcbnew.SaveBoard(sys.argv[1], board)
assert pcbnew.LoadBoard(sys.argv[1]) is not None
"""


def _run_native_python(
    native_python: Path, snippet: str, *arguments: Path, env: dict[str, str] | None = None
) -> None:
    """Only execute fixed test-controlled KiCad snippets on disposable files."""
    assert native_python.is_absolute()
    assert native_python.is_file()
    assert native_python.resolve(strict=True) == native_python
    result = subprocess.run(
        [str(native_python), "-I", "-c", snippet, *(str(path) for path in arguments)],
        env=env,
        capture_output=True,
        text=True,
        timeout=40,
        check=False,
        shell=False,
    )
    assert result.returncode == 0, result.stderr[-1200:]


def _canonical_ipc_fixture(tmp_path: Path, source: Path, native_python: Path) -> str:
    """Normalize a copied legacy fixture as the live KiCad IPC snapshot does."""
    disposable = tmp_path / "demo.kicad_pcb"
    shutil.copy2(source, disposable)
    _run_native_python(native_python, _NATIVE_NORMALIZE, disposable)
    snapshot = disposable.read_text(encoding="utf-8")
    assert '(uuid "' in snapshot
    return snapshot


def test_native_preflight_accepts_connected_route_but_rejects_new_shorts(
    tmp_path: Path, native_toolchain: tuple[Path, Path]
) -> None:
    root = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "benchmark_projects"
        / "fail_dirty_transfer_wrong_pad_nets"
    )
    pcb = root / "demo.kicad_pcb"
    project = root / "demo.kicad_pro"
    source = pcb.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    cli, native_python = native_toolchain

    shutil.copy2(project, tmp_path / "demo.kicad_pro")
    snapshot = _canonical_ipc_fixture(tmp_path, pcb, native_python)
    project = tmp_path / "demo.kicad_pro"

    good = run_route_drc_preflight(
        snapshot,
        [TrackSpec(10.95, 10, 19.05, 10, "F_Cu", 0.25, "MID")],
        project_file=project,
        kicad_cli=cli,
    )
    bad = run_route_drc_preflight(
        snapshot,
        [TrackSpec(9.05, 10, 19.05, 10, "F_Cu", 0.25, "MID")],
        project_file=project,
        kicad_cli=cli,
    )

    wrong_net = run_route_drc_preflight(
        snapshot,
        [TrackSpec(10.95, 10, 19.05, 10, "F_Cu", 0.25, "BROKEN")],
        project_file=project,
        kicad_cli=cli,
    )

    assert wrong_net["accepted"] is False
    assert wrong_net["introducedViolations"] == 0
    assert wrong_net["unconnectedBefore"] == 1
    assert wrong_net["unconnectedAfter"] == 0
    assert good == {
        "accepted": True,
        "introducedViolations": 0,
        "unconnectedBefore": 1,
        "unconnectedAfter": 0,
    }
    assert bad["accepted"] is False
    assert bad["introducedViolations"] >= 1
    assert hashlib.sha256(pcb.read_bytes()).hexdigest() == digest


def test_native_preflight_connects_two_through_hole_pads_on_back_copper(
    tmp_path: Path, native_toolchain: tuple[Path, Path]
) -> None:
    """Use a disposable native KiCad PTH board, preserving source fixture bytes."""
    root = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "benchmark_projects"
        / "fail_dirty_transfer_wrong_pad_nets"
    )
    source = root / "demo.kicad_pcb"
    baseline_sha = hashlib.sha256(source.read_bytes()).hexdigest()
    project = tmp_path / "demo.kicad_pro"
    pcb = tmp_path / "demo.kicad_pcb"
    shutil.copy2(root / "demo.kicad_pro", project)
    shutil.copy2(source, pcb)

    cli, native_python = native_toolchain
    native_conversion = """
import pcbnew
import sys

board = pcbnew.LoadBoard(sys.argv[1])
assert board is not None
identities = {("R1", "2"), ("R2", "1")}
converted = set()
for footprint in board.GetFootprints():
    for pad in footprint.Pads():
        key = (footprint.GetReference(), pad.GetNumber())
        if key not in identities:
            continue
        assert pad.GetNetname() == "MID"
        pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
        pad.SetDrillSize(
            pcbnew.VECTOR2I(pcbnew.FromMM(0.35), pcbnew.FromMM(0.35))
        )
        layers = pcbnew.LSET.AllCuMask()
        layers.AddLayer(pcbnew.F_Mask)
        layers.AddLayer(pcbnew.B_Mask)
        pad.SetLayerSet(layers)
        converted.add(key)
assert converted == identities
pcbnew.SaveBoard(sys.argv[1], board)
"""
    _run_native_python(native_python, native_conversion, pcb)

    evidence = run_route_drc_preflight(
        pcb.read_text(encoding="utf-8"),
        [TrackSpec(10.95, 10, 19.05, 10, "B_Cu", 0.25, "MID")],
        project_file=project,
        kicad_cli=cli,
    )
    assert evidence == {
        "accepted": True,
        "introducedViolations": 0,
        "unconnectedBefore": 1,
        "unconnectedAfter": 0,
    }
    assert hashlib.sha256(source.read_bytes()).hexdigest() == baseline_sha


def test_native_custom_track_width_rules_cannot_be_silently_skipped(
    tmp_path: Path, native_toolchain: tuple[Path, Path]
) -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "benchmark_projects"
        / "fail_dirty_transfer_wrong_pad_nets"
    )
    pro = tmp_path / "demo.kicad_pro"
    shutil.copy2(source / "demo.kicad_pro", pro)
    rules_file = tmp_path / "demo.kicad_dru"
    valid_rule = (
        "(version 1)\n"
        '(rule "MID min power trace"\n'
        "  (condition \"A.NetName == 'MID'\")\n"
        "  (constraint track_width (min 0.6000mm))\n"
        "  (severity error)\n"
        ")\n"
    )
    rules_file.write_text(valid_rule, encoding="utf-8")
    cli, native_python = native_toolchain
    pcb_text = _canonical_ipc_fixture(tmp_path, source / "demo.kicad_pcb", native_python)

    too_thin = run_route_drc_preflight(
        pcb_text,
        [TrackSpec(10.95, 10, 19.05, 10, "F_Cu", 0.25, "MID")],
        project_file=pro,
        kicad_cli=cli,
    )
    safe_width = run_route_drc_preflight(
        pcb_text,
        [TrackSpec(10.95, 10, 19.05, 10, "F_Cu", 0.70, "MID")],
        project_file=pro,
        kicad_cli=cli,
    )
    assert too_thin["accepted"] is False
    assert too_thin["introducedViolations"] >= 1
    assert safe_width["accepted"] is True

    # The KiCad CLI may return exit 0 when a malformed .kicad_dru is ignored.
    rules_file.write_text(
        "(rules\n"
        '(rule "MID min power trace" (condition "A.NetName == \'MID\'")\n'
        " (constraint track_width (min 0.6000mm)) (severity error))\n"
        ")\n",
        encoding="utf-8",
    )
    _checked_args = (pcb_text, [TrackSpec(10.95, 10, 19.05, 10, "F_Cu", 0.25, "MID")])
    _checked_kwargs = {"project_file": pro, "kicad_cli": cli}
    with pytest.raises(RoutePreflightError, match="custom.*rule|rule.*load"):
        run_route_drc_preflight(*_checked_args, **_checked_kwargs)


@pytest.mark.parametrize(
    ("rule_pair", "board_pair"),
    [
        (("USB_D_P", "USB_D_N"), ("USB_D_P", "USB_D_N")),
        (("/USB_DP", "/USB_DN"), ("/USB_DP", "/USB_DN")),
        (("/CLK_P0", "/CLK_N0"), ("/CLK_P0", "/CLK_N0")),
        (("/CLK_P0", "/CLK_N0"), ("/CLK_P1", "/CLK_N1")),
        (("/CLK_P0", "/CLK_N0"), ("/clk_P0", "/clk_N0")),
    ],
)
def test_native_usb_differential_pair_matched_skew_passes_and_mismatch_fails(
    tmp_path: Path,
    rule_pair: tuple[str, str],
    board_pair: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
    native_toolchain: tuple[Path, Path],
) -> None:
    """KiCad's native pair-skew DRC is a separate gate from connectivity."""
    config_home = tmp_path / "kicad-config"
    config_home.mkdir()
    monkeypatch.setenv("KICAD_CONFIG_HOME", str(config_home))
    source = (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "benchmark_projects"
        / "fail_dirty_transfer_wrong_pad_nets"
    )
    original_pcb = source / "demo.kicad_pcb"
    original_sha = hashlib.sha256(original_pcb.read_bytes()).hexdigest()
    board = tmp_path / "demo.kicad_pcb"
    shutil.copy2(original_pcb, board)
    shutil.copy2(source / "demo.kicad_pro", tmp_path / "demo.kicad_pro")
    rule_name, body = build_differential_pair_rule(*rule_pair, 0.25, 0.5, 0.1)
    (tmp_path / "demo.kicad_dru").write_text("(version 1)\n" + body + "\n", encoding="utf-8")
    cli, native_python = native_toolchain
    fixture_builder = """
import pcbnew
import sys
from pathlib import Path

root = Path(sys.argv[1])
board_file = root / "demo.kicad_pcb"
b = pcbnew.LoadBoard(str(board_file))
assert b is not None
nets = {}
for name in ("USB_D_P", "USB_D_N"):
    net = pcbnew.NETINFO_ITEM(b, name)
    b.Add(net)
    nets[name] = net
pads = {
    ("R1", "2"): ("USB_D_P", 10.95, 8.5),
    ("R2", "1"): ("USB_D_P", 19.05, 8.5),
    ("R1", "1"): ("USB_D_N", 10.95, 9.25),
    ("R2", "2"): ("USB_D_N", 19.05, 9.25),
}
seen = set()
for fp in b.GetFootprints():
    for pad in fp.Pads():
        key = (fp.GetReference(), pad.GetNumber())
        if key not in pads:
            continue
        net, x, y = pads[key]
        pad.SetNet(nets[net])
        pad.SetSize(pcbnew.VECTOR2I(pcbnew.FromMM(.45), pcbnew.FromMM(.45)))
        pad.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
        seen.add(key)
assert seen == set(pads)
pcbnew.SaveBoard(str(board_file), b)

for mode in ("matched", "mismatched"):
    design = pcbnew.LoadBoard(str(board_file))
    assert design is not None

    def add_track(net_name, x1, y1, x2, y2):
        track = pcbnew.PCB_TRACK(design)
        track.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(x1), pcbnew.FromMM(y1)))
        track.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(x2), pcbnew.FromMM(y2)))
        track.SetLayer(pcbnew.F_Cu)
        track.SetWidth(pcbnew.FromMM(.25))
        track.SetNet(design.FindNet(net_name))
        design.Add(track)

    add_track("USB_D_P", 10.95, 8.5, 19.05, 8.5)
    negative = [(10.95, 9.25), (19.05, 9.25)]
    if mode == "mismatched":
        negative = [
            (10.95, 9.25), (14, 9.25), (15, 10.25),
            (16, 9.25), (19.05, 9.25),
        ]
    for a, z in zip(negative, negative[1:]):
        add_track("USB_D_N", *a, *z)

    output = root / mode
    output.mkdir()
    for extension in ("pro", "dru"):
        (output / f"demo.kicad_{extension}").write_bytes(
            (root / f"demo.kicad_{extension}").read_bytes()
        )
    pcbnew.SaveBoard(str(output / "demo.kicad_pcb"), design)
"""
    # All names are fixed test parameters; never interpolate caller-controlled code.
    fixture_builder = fixture_builder.replace('"USB_D_P"', repr(board_pair[0])).replace(
        '"USB_D_N"', repr(board_pair[1])
    )
    result = subprocess.run(
        [str(native_python), "-c", fixture_builder, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-1200:]
    preflight = run_route_drc_preflight(
        board.read_text(encoding="utf-8"),
        [
            TrackSpec(10.95, 8.5, 19.05, 8.5, "F_Cu", 0.25, board_pair[0]),
            TrackSpec(10.95, 9.25, 19.05, 9.25, "F_Cu", 0.25, board_pair[1]),
        ],
        project_file=tmp_path / "demo.kicad_pro",
        kicad_cli=cli,
        pair_nets=frozenset(board_pair),
    )
    assert preflight["accepted"] is True
    assert preflight["introducedViolations"] == 0
    assert preflight["unconnectedBefore"] == 2
    assert preflight["unconnectedAfter"] == 0

    # Native NetName matching is case-insensitive. The rule-writing service
    # refuses existing board name collisions before emitting such a rule.
    rule_matches = tuple(name.casefold() for name in rule_pair) == tuple(
        name.casefold() for name in board_pair
    )
    for mode, should_violate in (("matched", False), ("mismatched", True)):
        case = tmp_path / mode
        report = case / "report.json"
        result = subprocess.run(
            [
                str(cli),
                "pcb",
                "drc",
                "--format",
                "json",
                "--output",
                str(report),
                str(case / "demo.kicad_pcb"),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert result.returncode == 0, result.stderr[-1000:]
        findings = json.loads(report.read_text(encoding="utf-8"))
        skew_errors = [
            entry
            for entry in findings["violations"]
            if entry.get("type") == "skew_out_of_range"
            and rule_name in entry.get("description", "")
        ]
        assert bool(skew_errors) is (should_violate and rule_matches)
        assert len(findings["unconnected_items"]) == 0

    # Tighten only the requested rule: native DRC must flag the actual
    # 0.5 mm gap on that pair, not on a sibling sharing its base name.
    _, tight_rule = build_differential_pair_rule(*rule_pair, 0.25, 0.6, 0.1)
    case = tmp_path / "matched"
    (case / "demo.kicad_dru").write_text("(version 1)\n" + tight_rule + "\n", encoding="utf-8")
    report = case / "gap-report.json"
    result = subprocess.run(
        [
            str(cli),
            "pcb",
            "drc",
            "--severity-all",
            "--format",
            "json",
            "--output",
            str(report),
            str(case / "demo.kicad_pcb"),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-1000:]
    findings = json.loads(report.read_text(encoding="utf-8"))
    gap_errors = [
        entry
        for entry in findings["violations"]
        if entry.get("type") == "diff_pair_gap_out_of_range"
        and rule_name in entry.get("description", "")
    ]
    assert bool(gap_errors) is rule_matches
    assert len(findings["unconnected_items"]) == 0

    assert hashlib.sha256(original_pcb.read_bytes()).hexdigest() == original_sha


@pytest.mark.anyio
async def test_native_generated_reviewed_rail_rule(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch, native_toolchain: tuple[Path, Path]
) -> None:
    """Real generated rule catches just the undersized target track."""
    from kicad_mcp.pcb.route_drc_preflight import _run_drc
    from kicad_mcp.server import build_server
    from kicad_mcp.tools.design_intent_state import PowerRailSpec, ProjectDesignIntent
    from kicad_mcp.tools.project import _persist_project_spec
    from tests.conftest import call_tool_payload, call_tool_text

    cli, native = native_toolchain
    private = sample_project / "native-config"
    private.mkdir()
    monkeypatch.setenv("KICAD_CONFIG_HOME", str(private))
    monkeypatch.setenv("KICAD_DOCUMENTS_HOME", str(private))
    pcb = sample_project / "demo.kicad_pcb"
    fixture = Path(__file__).resolve().parents[1] / "fixtures/benchmark_projects"
    shutil.copyfile(
        fixture / "fail_dirty_transfer_wrong_pad_nets/demo.kicad_pro",
        sample_project / "demo.kicad_pro",
    )
    _run_native_python(native, _NATIVE_RAIL_SCOPE, pcb)
    digest = hashlib.sha256(pcb.read_bytes()).hexdigest()
    server = build_server("pcb")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    _persist_project_spec(
        ProjectDesignIntent(power_rails=[PowerRailSpec(name="+5V", voltage_v=5, current_max_a=0.5)])
    )
    baseline = _run_drc(cli, pcb, sample_project / "baseline.json")
    assert not [v for v in baseline["violations"] if v["type"] == "track_width"]
    result = await call_tool_payload(
        server,
        "generate_board_constraints",
        {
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
        },
    )
    assert result["ok"] is True, result
    report = _run_drc(cli, pcb, sample_project / "generated.json")
    findings = [v for v in report["violations"] if v["type"] == "track_width"]
    assert len(findings) == 1
    assert "Reviewed rail width +5V In1.Cu" in findings[0]["description"]
    assert findings[0]["items"][0]["pos"] == {"x": 5.0, "y": 10.0}
    assert hashlib.sha256(pcb.read_bytes()).hexdigest() == digest


_NATIVE_RAIL_SCOPE = """
import pcbnew, sys
b = pcbnew.BOARD()
b.SetCopperLayerCount(4)
def v(x, y):
    return pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
for a, c in [((0,0),(30,0)),((30,0),(30,30)),((30,30),(0,30)),((0,30),(0,0))]:
    s = pcbnew.PCB_SHAPE(b)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(v(*a))
    s.SetEnd(v(*c))
    s.SetLayer(pcbnew.Edge_Cuts)
    b.Add(s)
for name in ('+5V','OTHER'):
    b.Add(pcbnew.NETINFO_ITEM(b,name))
for name,layer,y,w in [
    ('+5V',pcbnew.F_Cu,5,.25),('+5V',pcbnew.In1_Cu,10,.25),
    ('OTHER',pcbnew.In1_Cu,15,.25),('+5V',pcbnew.In1_Cu,20,.5),
]:
    t=pcbnew.PCB_TRACK(b)
    t.SetStart(v(5,y))
    t.SetEnd(v(20,y))
    t.SetWidth(pcbnew.FromMM(w))
    t.SetLayer(layer)
    t.SetNetCode(b.FindNet(name).GetNetCode())
    b.Add(t)
assert pcbnew.SaveBoard(sys.argv[1],b)
"""
