"""Regression tests for fixed-name report and state destinations."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from kicad_mcp.config import reset_config
from kicad_mcp.tools import dfm, pcb, schematic_transfer, validation


@pytest.fixture
def isolated_output(sample_project: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("KICAD_MCP_WORKSPACE_ROOT", str(sample_project))
    reset_config()
    output = sample_project / "output"
    output.mkdir(exist_ok=True)
    return output


def _unsafe_entry(path: Path, kind: str, sentinel: Path) -> None:
    if kind == "directory":
        path.mkdir()
        return
    try:
        if kind == "hardlink":
            os.link(sentinel, path)
        else:
            path.symlink_to(sentinel if kind == "symlink" else sentinel.with_suffix(".missing"))
    except (OSError, NotImplementedError):
        pytest.skip(f"{kind} unavailable")


@pytest.mark.parametrize("kind", ["symlink", "dangling", "hardlink", "directory"])
@pytest.mark.parametrize(
    "name",
    [
        "erc_report.json",
        "validate_erc.json",
        "schematic_quality_gate.json",
        "release_readiness_erc.json",
        "power_flag_erc_report.json",
        "pcb_sync.net",
    ],
)
def test_report_destinations_refuse_unsafe_entries(
    isolated_output: Path, monkeypatch: pytest.MonkeyPatch, name: str, kind: str
) -> None:
    sentinel = isolated_output.parent.parent / "sentinel.txt"
    sentinel.write_bytes(b"unchanged")
    target = isolated_output / name
    _unsafe_entry(target, kind, sentinel)

    def forbidden_cli(*args: object, **kwargs: object) -> tuple[int, str, str]:
        pytest.fail("CLI must not run on an unsafe output destination")

    monkeypatch.setattr(validation, "_run_cli_variants", forbidden_cli)
    monkeypatch.setattr(pcb, "_run_cli_variants", forbidden_cli)
    monkeypatch.setattr(schematic_transfer.export_support, "_run_cli_variants", forbidden_cli)
    if name == "pcb_sync.net":
        for export in (pcb._export_schematic_net_map, schematic_transfer._export_schematic_net_map):
            with pytest.raises(ValueError, match="redirected or non-regular"):
                export()
    else:
        path, report, error = validation._run_erc_report(name)
        assert path == target
        assert report is None and error
    assert sentinel.read_bytes() == b"unchanged"
    assert not sentinel.with_suffix(".missing").exists()
    if kind in {"symlink", "dangling"}:
        assert target.is_symlink()
    elif kind == "hardlink":
        assert os.path.samefile(target, sentinel)
    else:
        assert target.is_dir()


@pytest.mark.parametrize("kind", ["symlink", "dangling", "hardlink", "directory"])
@pytest.mark.parametrize("state", ["dfm", "stackup"])
def test_state_destinations_refuse_unsafe_entries(
    isolated_output: Path, state: str, kind: str
) -> None:
    sentinel = isolated_output.parent.parent / "sentinel.txt"
    sentinel.write_bytes(b"unchanged")
    name = "active_dfm_profile.json" if state == "dfm" else pcb.STACKUP_STATE_FILE
    target = isolated_output / name
    _unsafe_entry(target, kind, sentinel)
    read = dfm._selected_profile if state == "dfm" else pcb._load_stackup_state
    with pytest.raises(ValueError, match="redirected or non-regular"):
        read()
    with pytest.raises(ValueError, match="redirected or non-regular"):
        if state == "dfm":
            dfm._write_active_profile_selection("JLCPCB", "standard")
        else:
            pcb._write_stackup_state([])
    assert sentinel.read_bytes() == b"unchanged"
    assert not sentinel.with_suffix(".missing").exists()


@pytest.mark.parametrize("name", ["erc_report.json", "pcb_sync.net"])
@pytest.mark.parametrize(
    "outcome", ["missing", "fresh", "redirected_stage", "redirected_destination"]
)
def test_reports_use_only_fresh_safe_output(
    isolated_output: Path, monkeypatch: pytest.MonkeyPatch, name: str, outcome: str
) -> None:
    sentinel = isolated_output.parent.parent / "sentinel.txt"
    sentinel.write_bytes(b"unchanged")
    target = isolated_output / name
    old = (
        b'{"violations": []}'
        if name.endswith(".json")
        else b'(net (name "STALE") (node (ref "R1") (pin "1")))'
    )
    target.write_bytes(old)
    fresh = (
        b'{"sheets": [{"violations": []}]}'
        if name.endswith(".json")
        else b'(net (name "FRESH") (node (ref "R1") (pin "1")))'
    )

    def native(variants: list[list[str]]) -> tuple[int, str, str]:
        staged = Path(variants[0][variants[0].index("--output") + 1])
        assert staged.parent.parent == isolated_output
        assert staged != target and not staged.exists()
        if outcome == "missing":
            return 0, "", ""
        if outcome == "redirected_stage":
            _unsafe_entry(staged, "symlink", sentinel)
        else:
            staged.write_bytes(fresh)
        if outcome == "redirected_destination":
            target.unlink()
            _unsafe_entry(target, "symlink", sentinel)
        return 0, "", ""

    monkeypatch.setattr(validation, "_run_cli_variants", native)
    monkeypatch.setattr(schematic_transfer.export_support, "_run_cli_variants", native)
    if name.endswith(".json"):
        _, report, note = validation._run_erc_report(name)
        assert (report is not None) == (outcome == "fresh")
        assert bool(note) == (outcome != "fresh")
    elif outcome.startswith("redirected"):
        with pytest.raises(ValueError, match="redirected or non-regular"):
            schematic_transfer._export_schematic_net_map()
    else:
        nets, note = schematic_transfer._export_schematic_net_map()
        assert nets == ({("R1", "1"): "FRESH"} if outcome == "fresh" else {})
        assert bool(note) == (outcome != "fresh")
    assert sentinel.read_bytes() == b"unchanged"
    if outcome == "redirected_destination":
        assert target.is_symlink()
    else:
        assert target.read_bytes() == (fresh if outcome == "fresh" else old)
    assert not list(isolated_output.glob(".report-*"))
