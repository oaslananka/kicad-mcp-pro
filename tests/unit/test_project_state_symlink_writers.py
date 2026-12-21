"""Regression tests for GHSA-7x7m-cc3h-rx84.

Every project-local ``.kicad-mcp`` sidecar writer must refuse a symlink, hard link,
non-regular entry or redirected directory committed into an untrusted project, and
must leave the link target untouched.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from kicad_mcp.config import reset_config
from kicad_mcp.errors import UnsafePathError
from kicad_mcp.export.output_safety import (
    project_state_dir,
    project_state_file,
    write_state_json,
)
from kicad_mcp.models.sch_transaction import StoredPlan
from kicad_mcp.resources.gate_history import GateHistory
from kicad_mcp.routing import tuning_profiles
from kicad_mcp.tools import (
    pcb,
    sch_transaction,
    schematic,
    test_points,
    validation,
    variants,
    visual_baseline,
)
from kicad_mcp.validation.policy_state import ValidationPolicyStateService

KINDS = ["symlink", "dangling", "hardlink", "directory"]
SIDECAR = ".kicad-mcp"


@pytest.fixture
def workspace(sample_project: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("KICAD_MCP_WORKSPACE_ROOT", str(sample_project))
    reset_config()
    return sample_project


@pytest.fixture
def sentinel(workspace: Path) -> Path:
    path = workspace.parent / "sentinel.txt"
    path.write_bytes(b"unchanged")
    return path


def _unsafe_entry(path: Path, kind: str, sentinel: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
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


def _assert_untouched(sentinel: Path) -> None:
    assert sentinel.read_bytes() == b"unchanged"
    assert not sentinel.with_suffix(".missing").exists()


def _policy_service(project: Path) -> ValidationPolicyStateService:
    return ValidationPolicyStateService(
        project_dir=lambda: project,
        run_drc_report=lambda _name: (None, None, None),
        report_entries=lambda _payload, _key: [],
        now=lambda: datetime(2026, 12, 21, tzinfo=UTC),
    )


def _plan_stub() -> StoredPlan:
    stub = SimpleNamespace(plan=SimpleNamespace(plan_id="plan_0123456789ab"), as_dict=lambda: {})
    return cast(StoredPlan, stub)


# (relative sidecar path, writer). Each writer must persist through the safe helpers.
WRITERS: dict[str, tuple[str, Callable[[Path], object]]] = {
    "test_points": (
        f"{SIDECAR}/test_points.json",
        lambda _ws: test_points._save_test_points({"test_points": []}),
    ),
    "pcb_state": (
        f"{SIDECAR}/pcb_blocks.json",
        lambda _ws: pcb._save_pcb_state("pcb_blocks.json", {"blocks": {}}),
    ),
    "drc_rules_state": (
        f"{SIDECAR}/drc_rules_state.json",
        lambda _ws: validation._save_drc_state({"enabled": {}, "severity": {}}),
    ),
    "drc_exclusions": (
        f"{SIDECAR}/drc_exclusions.json",
        lambda ws: _policy_service(ws)._save_drc_exclusions({"exclusions": []}),
    ),
    "tuning_profiles": (
        f"{SIDECAR}/tuning_profiles.json",
        lambda ws: tuning_profiles.save_state_file(ws, "tuning_profiles.json", {"profiles": {}}),
    ),
    "schematic_state": (
        f"{SIDECAR}/pin_swaps.json",
        lambda _ws: schematic._save_schematic_state("pin_swaps.json", {"swaps": []}),
    ),
    "visual_baseline_meta": (
        f"{SIDECAR}/visual_baselines/sheet.json",
        lambda _ws: visual_baseline._write_baseline_meta("sheet", {"sheet": "sheet"}),
    ),
    "schematic_plan": (
        f"{SIDECAR}/plans/plan_0123456789ab.json",
        lambda _ws: sch_transaction._save_stored(_plan_stub()),
    ),
}

LOADERS: dict[str, tuple[str, Callable[[Path], object]]] = {
    "test_points": (
        f"{SIDECAR}/test_points.json",
        lambda _ws: test_points._load_test_points(),
    ),
    "pcb_state": (
        f"{SIDECAR}/pcb_blocks.json",
        lambda _ws: pcb._load_pcb_state("pcb_blocks.json", {"blocks": {}}),
    ),
    "drc_rules_state": (
        f"{SIDECAR}/drc_rules_state.json",
        lambda _ws: validation._load_drc_state(),
    ),
    "drc_exclusions": (
        f"{SIDECAR}/drc_exclusions.json",
        lambda ws: _policy_service(ws)._load_drc_exclusions(),
    ),
    "tuning_profiles": (
        f"{SIDECAR}/tuning_profiles.json",
        lambda ws: tuning_profiles.load_state_file(ws, "tuning_profiles.json", {"profiles": {}}),
    ),
    "schematic_state": (
        f"{SIDECAR}/pin_swaps.json",
        lambda _ws: schematic._load_schematic_state("pin_swaps.json", {"swaps": []}),
    ),
}


@pytest.mark.parametrize("name", sorted(WRITERS))
def test_state_writer_writes_regular_file_for_clean_project(workspace: Path, name: str) -> None:
    relative, writer = WRITERS[name]

    writer(workspace)

    written = workspace / relative
    assert written.is_file() and not written.is_symlink()
    assert [item.name for item in written.parent.iterdir()] == [written.name]


@pytest.mark.parametrize("name", sorted(WRITERS))
@pytest.mark.parametrize("kind", KINDS)
def test_state_writer_refuses_unsafe_destination(
    workspace: Path, sentinel: Path, name: str, kind: str
) -> None:
    relative, writer = WRITERS[name]
    _unsafe_entry(workspace / relative, kind, sentinel)

    with pytest.raises(UnsafePathError):
        writer(workspace)

    _assert_untouched(sentinel)


@pytest.mark.parametrize("name", sorted(WRITERS))
def test_state_writer_refuses_symlinked_sidecar_directory(
    workspace: Path, tmp_path: Path, name: str
) -> None:
    _relative, writer = WRITERS[name]
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (workspace / SIDECAR).symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink unavailable")

    with pytest.raises(UnsafePathError):
        writer(workspace)

    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("name", sorted(LOADERS))
@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_state_loader_refuses_linked_state_file(
    workspace: Path, sentinel: Path, name: str, kind: str
) -> None:
    relative, loader = LOADERS[name]
    _unsafe_entry(workspace / relative, kind, sentinel)

    with pytest.raises(UnsafePathError):
        loader(workspace)

    _assert_untouched(sentinel)


@pytest.mark.parametrize("kind", KINDS)
def test_gate_history_refuses_unsafe_database(workspace: Path, sentinel: Path, kind: str) -> None:
    _unsafe_entry(workspace / SIDECAR / "gate_history.db", kind, sentinel)

    with pytest.raises(UnsafePathError):
        GateHistory.for_active_project()

    _assert_untouched(sentinel)


def test_gate_history_refuses_symlinked_sidecar_directory(workspace: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (workspace / SIDECAR).symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlink unavailable")

    with pytest.raises(UnsafePathError):
        GateHistory.for_active_project()

    assert list(outside.iterdir()) == []


def test_project_state_helpers_create_nested_regular_directories(tmp_path: Path) -> None:
    path = project_state_file(tmp_path, SIDECAR, "visual_baselines", "sheet.json")

    assert path == tmp_path / SIDECAR / "visual_baselines" / "sheet.json"
    assert path.parent.is_dir() and not path.parent.is_symlink()
    assert project_state_dir(tmp_path, SIDECAR) == tmp_path / SIDECAR


def test_project_state_dir_refuses_regular_file_component(tmp_path: Path) -> None:
    (tmp_path / SIDECAR).write_text("not a directory", encoding="utf-8")

    with pytest.raises(UnsafePathError):
        project_state_dir(tmp_path, SIDECAR)


def test_write_state_json_replaces_regular_file(tmp_path: Path) -> None:
    target = tmp_path / "state.json"
    target.write_text("{}", encoding="utf-8")

    write_state_json(target, {"a": 1})

    assert target.read_text(encoding="utf-8") == '{\n  "a": 1\n}'
    assert [item.name for item in tmp_path.iterdir()] == ["state.json"]


# --- variants sidecar: a link to another file *inside* the project ------------------


def _variant_state() -> dict[str, object]:
    return {
        "default_variant": "default",
        "active_variant": "default",
        "variants": {"default": {"overrides": {}}},
    }


@pytest.fixture
def sidecar_variants_project(workspace: Path) -> Path:
    """Make the variants sidecar the active store instead of the .kicad_pro file."""
    (workspace / "demo.kicad_pro").unlink()
    reset_config()
    return workspace


@pytest.mark.parametrize("kind", ["symlink", "dangling", "hardlink", "directory"])
def test_variants_sidecar_refuses_in_project_redirect(
    sidecar_variants_project: Path, kind: str
) -> None:
    victim = sidecar_variants_project / "demo.kicad_pcb"
    victim_before = victim.read_bytes()
    sentinel_inside = sidecar_variants_project / "victim.txt"
    sentinel_inside.write_bytes(b"unchanged")
    _unsafe_entry(sidecar_variants_project / SIDECAR / "variants.json", kind, sentinel_inside)

    with pytest.raises(UnsafePathError):
        variants._save_state(_variant_state())

    assert sentinel_inside.read_bytes() == b"unchanged"
    assert not sentinel_inside.with_suffix(".missing").exists()
    assert victim.read_bytes() == victim_before


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_variants_sidecar_loader_refuses_in_project_link(
    sidecar_variants_project: Path, kind: str
) -> None:
    sentinel_inside = sidecar_variants_project / "victim.txt"
    sentinel_inside.write_bytes(b"unchanged")
    _unsafe_entry(sidecar_variants_project / SIDECAR / "variants.json", kind, sentinel_inside)

    with pytest.raises(UnsafePathError):
        variants._load_state()


def test_variants_sidecar_writes_regular_file(sidecar_variants_project: Path) -> None:
    variants._save_state(_variant_state())

    written = sidecar_variants_project / SIDECAR / "variants.json"
    assert written.is_file() and not written.is_symlink()
    assert [item.name for item in written.parent.iterdir()] == ["variants.json"]
