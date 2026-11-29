from __future__ import annotations

import math
import os
from pathlib import Path

import pytest

from kicad_mcp.server import build_server
from kicad_mcp.utils.ngspice import NgspiceRunner, SimulationResult
from tests.conftest import call_tool_text


@pytest.fixture
def native_runner(monkeypatch: pytest.MonkeyPatch) -> NgspiceRunner:
    configured = os.environ.get("KICAD_MCP_NATIVE_NGSPICE_CLI")
    if not configured:
        pytest.skip("Set KICAD_MCP_NATIVE_NGSPICE_CLI to an installed console executable.")
    # Exercise the actual CLI backend even on hosts with optional InSpice.
    monkeypatch.setattr("kicad_mcp.utils.ngspice._import_inspice_modules", lambda: None)
    from kicad_mcp.config import get_config

    isolation = get_config().ngspice_isolation
    return NgspiceRunner(Path(configured), cli_timeout=15, isolation=isolation)


def test_native_cli_success_and_failed_run_preserves_reports(
    native_runner: NgspiceRunner, tmp_path: Path
) -> None:
    net = tmp_path / "divider.cir"
    net.write_text("Divider\nV1 in 0 10\nR1 in out 1k\nR2 out 0 2k\n.end\n")
    before = net.read_bytes()
    output = tmp_path / "output with spaces"
    result = native_runner.run_operating_point(net, output, ["out"])
    assert result.backend == "ngspice-cli"
    assert next(t for t in result.traces if t.name == "out").values == pytest.approx([20 / 3])
    reports = {p.name: p.read_bytes() for p in output.iterdir()}
    assert len(reports) == 4
    bad = tmp_path / "invalid.cir"
    bad.write_text("Invalid circuit\nR1 foo bar 1k\n.end\n")
    with pytest.raises(RuntimeError, match="ngspice"):
        native_runner.run_operating_point(bad, output, ["missing"])
    assert reports == {p.name: p.read_bytes() for p in output.iterdir()}
    assert net.read_bytes() == before


def test_native_cli_ac_phase_degrees_and_single_scale(
    native_runner: NgspiceRunner, tmp_path: Path
) -> None:
    net = tmp_path / "rc.cir"
    net.write_text("RC lowpass\nV1 in 0 AC 1\nR1 in out 1k\nC1 out 0 1u\n.end\n")
    result = native_runner.run_ac_analysis(
        net,
        tmp_path / "output",
        ["out"],
        start_freq_hz=10,
        stop_freq_hz=10000,
        points_per_decade=10,
    )
    assert result.backend == "ngspice-cli"
    assert result.x_values[0] == pytest.approx(10)
    assert result.x_values[-1] == pytest.approx(10000)
    assert [t.name for t in result.traces] == ["out"]
    trace = result.traces[0]
    expected_magnitude = [1 / math.hypot(1, 2 * math.pi * f * 0.001) for f in result.x_values]
    expected_phase = [-math.degrees(math.atan(2 * math.pi * f * 0.001)) for f in result.x_values]
    assert trace.values == pytest.approx(expected_magnitude, abs=1e-6)
    assert trace.phase_values == pytest.approx(expected_phase, abs=1e-5)


def test_native_cli_ac_without_probes_has_only_scale(
    native_runner: NgspiceRunner, tmp_path: Path
) -> None:
    net = tmp_path / "rc.cir"
    net.write_text("RC lowpass\nV1 in 0 AC 1\nR1 in out 1k\nC1 out 0 1u\n.end\n")
    result = native_runner.run_ac_analysis(
        net,
        tmp_path / "output",
        [],
        start_freq_hz=10,
        stop_freq_hz=10000,
        points_per_decade=10,
    )
    assert result.x_values[0] == pytest.approx(10)
    assert result.x_values[-1] == pytest.approx(10000)
    assert result.traces == []


@pytest.mark.parametrize("probes", [["out"], []])
def test_native_cli_dc_sweep_has_no_scale_trace(
    native_runner: NgspiceRunner, tmp_path: Path, probes: list[str]
) -> None:
    net = tmp_path / "divider.cir"
    net.write_text("Divider\nV1 in 0 10\nR1 in out 1k\nR2 out 0 2k\n.end\n")
    result = native_runner.run_dc_sweep(
        net,
        tmp_path / "output",
        probes,
        source_ref="V1",
        start_v=0,
        stop_v=10,
        step_v=2,
    )
    assert result.x_values == pytest.approx([0, 2, 4, 6, 8, 10])
    assert "v-sweep" not in [t.name for t in result.traces]
    if probes:
        assert [t.name for t in result.traces] == probes
    trace = next(t for t in result.traces if t.name == "out")
    assert trace.values == pytest.approx([v * 2 / 3 for v in result.x_values])


@pytest.mark.parametrize("probes", [["out"], []])
def test_native_cli_transient_has_no_scale_trace(
    native_runner: NgspiceRunner, tmp_path: Path, probes: list[str]
) -> None:
    net = tmp_path / "rc.cir"
    net.write_text("RC\nV1 in 0 PULSE(0 1 0 1n 1n 10m 20m)\nR1 in out 1k\nC1 out 0 1u\n.end\n")
    result = native_runner.run_transient_analysis(
        net,
        tmp_path / "output",
        probes,
        stop_time_s=0.005,
        step_time_s=0.0001,
    )
    assert result.x_values[0] == 0
    assert result.x_values[-1] == pytest.approx(0.005)
    assert [t.name for t in result.traces] == probes
    if probes:
        assert result.traces[0].values[-1] == pytest.approx(1 - math.exp(-5), abs=5e-5)


@pytest.mark.parametrize("kind", ["include", "nested", "library"])
def test_native_cli_relative_model_files(
    native_runner: NgspiceRunner, tmp_path: Path, kind: str
) -> None:
    models = tmp_path / "model files"
    models.mkdir()
    (models / "resistor.inc").write_text(".param resistance=2k\n")
    (models / "reference.inc").write_text('.include "resistor.inc"\n')
    (models / "corners.lib").write_text(".lib nominal\n.param resistance=2k\n.endl nominal\n")
    declarations = {
        "include": '.include "model files/resistor.inc"',
        "nested": '.include "model files/reference.inc"',
        "library": '.lib "model files/corners.lib" nominal',
    }
    net = tmp_path / "divider.cir"
    net.write_text(
        f"Divider\n{declarations[kind]}\nV1 in 0 10\nR1 in out 1k\nR2 out 0 {{resistance}}\n.end\n"
    )
    sources = [net, *models.iterdir()]
    before = {p: p.read_bytes() for p in sources}
    result = native_runner.run_operating_point(net, tmp_path / "output", ["out"])
    assert next(t for t in result.traces if t.name == "out").values == pytest.approx([20 / 3])
    assert {p: p.read_bytes() for p in sources} == before


@pytest.mark.anyio
async def test_native_mcp_resolves_models_relative_to_original_deck(
    native_runner: NgspiceRunner, sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = native_runner.resolve_cli()
    monkeypatch.setattr("kicad_mcp.utils.ngspice.discover_ngspice_cli", lambda configured=None: cli)
    source = sample_project / "circuits"
    source.mkdir()
    models = source / "models"
    models.mkdir()
    inner = models / "resistor.inc"
    inner.write_text(".param resistance=2k\n")
    outer = models / "reference.inc"
    outer.write_text('.include "resistor.inc"\n')
    net = source / "divider.cir"
    net.write_text(
        'Divider\n.include "models/reference.inc"\nV1 in 0 10\n'
        "R1 in out 1k\nR2 out 0 {resistance}\n.end\n"
    )
    before = {p: p.read_bytes() for p in [inner, outer, net]}
    server = build_server("full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    result = await call_tool_text(
        server,
        "sim_run_operating_point",
        {"netlist_path": "circuits/divider.cir", "probe_nets": ["out"]},
    )
    assert "Operating point analysis (ngspice-cli)" in result
    assert "out: 6.66667" in result
    assert {p: p.read_bytes() for p in [inner, outer, net]} == before


@pytest.mark.anyio
async def test_native_mcp_resolves_persisted_directive_from_project_root(
    native_runner: NgspiceRunner, sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = native_runner.resolve_cli()
    monkeypatch.setattr("kicad_mcp.utils.ngspice.discover_ngspice_cli", lambda configured=None: cli)
    source = sample_project / "circuits"
    source.mkdir()
    model = sample_project / "resistor.inc"
    model.write_text(".param resistance=2k\n")
    net = source / "divider.cir"
    net.write_text("Divider\nV1 in 0 10\nR1 in out 1k\nR2 out 0 {resistance}\n.end\n")
    before = {p: p.read_bytes() for p in [model, net]}
    server = build_server("full")
    await call_tool_text(server, "kicad_set_project", {"project_dir": str(sample_project)})
    directive = await call_tool_text(
        server, "sim_add_spice_directive", {"directive": '.include "resistor.inc"'}
    )
    assert "Stored simulation directive" in directive
    result = await call_tool_text(
        server,
        "sim_run_operating_point",
        {"netlist_path": "circuits/divider.cir", "probe_nets": ["out"]},
    )
    assert "Operating point analysis (ngspice-cli)" in result
    assert "out: 6.66667" in result
    assert {p: p.read_bytes() for p in [model, net]} == before


def test_native_linux_isolation_limit_preserves_previous_result(
    native_runner: NgspiceRunner,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kicad_mcp.config import get_config
    from kicad_mcp.utils import spice_isolation

    if get_config().ngspice_isolation != "linux-isolated":
        pytest.skip("Requires explicit native Linux isolation mode.")
    deck = tmp_path / "rc.cir"
    deck.write_text("RC\nV1 in 0 PULSE(0 1 0 1n 1n 10m 20m)\nR1 in out 1k\nC1 out 0 1u\n.end\n")
    output = tmp_path / "output"
    before = deck.read_bytes()

    def run() -> SimulationResult:
        return native_runner.run_transient_analysis(
            deck,
            output,
            ["out"],
            stop_time_s=0.005,
            step_time_s=0.0001,
        )

    result = run()
    assert "Execution: linux-isolated (per-process limits)." in result.notes
    assert result.x_values[-1] == pytest.approx(0.005)
    prior = {p.name: p.read_bytes() for p in output.iterdir()}
    assert len(prior) == 4
    monkeypatch.setattr(spice_isolation, "_FILE_LIMIT", 1024)
    with pytest.raises(RuntimeError, match="ngspice"):
        run()
    assert prior == {p.name: p.read_bytes() for p in output.iterdir()}
    assert before == deck.read_bytes()
