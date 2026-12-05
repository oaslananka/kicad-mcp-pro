from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from kicad_mcp.config import KiCadMCPConfig
from kicad_mcp.errors import KiCadNotRunningError, UnsafePathError, error_payload
from kicad_mcp.path_safety import resolve_child_sheet, resolve_repo_or_temp
from kicad_mcp.utils.paths import relative_subpath, resolve_under

REPO_ROOT = Path(__file__).resolve().parents[2]
PATH_REGRESSION_CASES = json.loads(
    (REPO_ROOT / "test-fixtures" / "path-regression-cases.json").read_text(encoding="utf-8")
)


def test_resolve_within_project_blocks_traversal(sample_project: Path) -> None:
    cfg = KiCadMCPConfig(project_dir=sample_project)

    with pytest.raises(UnsafePathError):
        cfg.resolve_within_project("../outside.txt")


def test_explicit_workspace_blocks_outside_absolute_path(tmp_path: Path, fake_cli: Path) -> None:
    workspace = tmp_path / "workspace"
    project = workspace / "project"
    outside = tmp_path / "outside.txt"
    project.mkdir(parents=True)
    outside.write_text("x", encoding="utf-8")

    cfg = KiCadMCPConfig(kicad_cli=fake_cli, workspace_root=workspace, project_dir=project)

    with pytest.raises(UnsafePathError):
        cfg.resolve_within_project(outside)


def test_rejected_project_outside_workspace_leaves_active_project_unchanged(
    tmp_path: Path,
    fake_cli: Path,
) -> None:
    workspace = tmp_path / "workspace"
    project = workspace / "project"
    outside = tmp_path / "outside"
    project.mkdir(parents=True)
    outside.mkdir()
    (outside / "evil.kicad_pcb").write_text("(kicad_pcb)", encoding="utf-8")
    cfg = KiCadMCPConfig(kicad_cli=fake_cli, workspace_root=workspace, project_dir=project)
    before = (
        cfg.project_dir,
        cfg.project_file,
        cfg.pcb_file,
        cfg.sch_file,
        cfg.output_dir,
        cfg.project_dir_is_explicit,
    )

    with pytest.raises(UnsafePathError):
        cfg.apply_project(outside, pcb_file=outside / "evil.kicad_pcb", explicit=True)

    after = (
        cfg.project_dir,
        cfg.project_file,
        cfg.pcb_file,
        cfg.sch_file,
        cfg.output_dir,
        cfg.project_dir_is_explicit,
    )
    assert after == before
    assert cfg.project_root == project.resolve()
    with pytest.raises(UnsafePathError):
        cfg.resolve_within_project(outside / "evil.kicad_pcb")


def test_rejected_output_dir_outside_workspace_leaves_active_project_unchanged(
    tmp_path: Path,
    fake_cli: Path,
) -> None:
    workspace = tmp_path / "workspace"
    project = workspace / "project"
    other = workspace / "other"
    project.mkdir(parents=True)
    other.mkdir()
    cfg = KiCadMCPConfig(kicad_cli=fake_cli, workspace_root=workspace, project_dir=project)
    original_output = cfg.output_dir

    with pytest.raises(UnsafePathError):
        cfg.apply_project(other, output_dir=tmp_path / "escape")

    assert cfg.project_dir == project.resolve()
    assert cfg.output_dir == original_output

    cfg.apply_project(other)

    assert cfg.project_dir == other.resolve()
    assert cfg.output_dir == other.resolve() / "output"


def test_output_subdir_blocks_parent_traversal(sample_project: Path) -> None:
    cfg = KiCadMCPConfig(project_dir=sample_project)

    with pytest.raises(UnsafePathError):
        cfg.ensure_output_dir("../escape")


def test_path_utils_wrapper_resolves_safe_paths(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    nested = workspace / "project" / "board.kicad_pcb"
    nested.parent.mkdir(parents=True)
    nested.write_text("(kicad_pcb)", encoding="utf-8")

    assert resolve_under(workspace, "project/board.kicad_pcb") == nested
    assert resolve_under(workspace, nested) == nested
    assert relative_subpath("exports/gerbers") == Path("exports/gerbers")


def test_cross_platform_path_fixture_covers_required_mcp_scenarios() -> None:
    assert PATH_REGRESSION_CASES["trackingIssue"] == "OASLANA-112"
    assert [scenario["id"] for scenario in PATH_REGRESSION_CASES["scenarios"]] == [
        "project-path-with-spaces",
        "unicode-project-path",
        "reserved-url-characters",
        "mixed-separators",
        "long-path",
        "symlinked-project-root",
        "windows-unc-path",
    ]
    assert "windows-2025-vs2026" in PATH_REGRESSION_CASES["ciMatrix"]


@pytest.mark.parametrize(
    ("scenario_id", "directory_name", "file_base"),
    [
        (
            scenario["id"],
            scenario["directoryName"],
            scenario["fileBase"],
        )
        for scenario in PATH_REGRESSION_CASES["scenarios"]
        if {"directoryName", "fileBase"}.issubset(scenario)
        and "symlink" not in scenario["tags"]
        and "long-path" not in scenario["tags"]
    ],
)
def test_mcp_project_paths_accept_spaces_unicode_and_special_characters(
    tmp_path: Path,
    fake_cli: Path,
    scenario_id: str,
    directory_name: str,
    file_base: str,
) -> None:
    workspace = tmp_path / "workspace"
    project = workspace / directory_name
    project.mkdir(parents=True)
    board = project / f"{file_base}.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")

    cfg = KiCadMCPConfig(kicad_cli=fake_cli, workspace_root=workspace, project_dir=project)

    assert scenario_id
    assert cfg.resolve_within_project(board.name) == board.resolve()


def test_mcp_path_safety_accepts_symlinked_project_roots_when_the_os_allows_symlinks(
    tmp_path: Path, fake_cli: Path
) -> None:
    scenario = next(
        scenario
        for scenario in PATH_REGRESSION_CASES["scenarios"]
        if scenario["id"] == "symlinked-project-root"
    )
    workspace = tmp_path / "workspace"
    target = workspace / scenario["directoryName"]
    link = workspace / scenario["linkName"]
    target.mkdir(parents=True)
    board = target / f"{scenario['fileBase']}.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf-8")
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        assert exc.errno is not None
        return

    cfg = KiCadMCPConfig(kicad_cli=fake_cli, workspace_root=workspace, project_dir=link)

    assert cfg.resolve_within_project(board.name) == board.resolve()


def test_mcp_path_safety_rejects_windows_unc_paths_on_non_windows_hosts(tmp_path: Path) -> None:
    scenario = next(
        scenario
        for scenario in PATH_REGRESSION_CASES["scenarios"]
        if scenario["id"] == "windows-unc-path"
    )
    if os.name == "nt":
        pytest.skip("Windows hosts validate UNC paths with native pathlib semantics.")

    with pytest.raises(UnsafePathError, match=scenario["expectedNonWindowsError"]):
        resolve_under(tmp_path, scenario["rawPath"])

    with pytest.raises(UnsafePathError, match=scenario["expectedNonWindowsError"]):
        relative_subpath(scenario["rawPath"])

    with pytest.raises(UnsafePathError, match=scenario["expectedNonWindowsError"]):
        resolve_under(tmp_path, Path(scenario["rawPath"]))


def test_mcp_path_safety_accepts_posix_colon_relative_paths(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("Colon-separated relative paths are POSIX-specific.")

    expected = tmp_path / "a:b" / "board.kicad_pcb"

    assert resolve_under(tmp_path, "a:b/board.kicad_pcb") == expected.resolve()


def test_mcp_path_safety_handles_long_paths_or_surfaces_platform_limit(
    tmp_path: Path, fake_cli: Path
) -> None:
    scenario = next(
        scenario for scenario in PATH_REGRESSION_CASES["scenarios"] if scenario["id"] == "long-path"
    )
    workspace = tmp_path / "workspace"
    project = workspace / scenario["directoryName"]
    board = project / f"{scenario['fileBase']}.kicad_pcb"
    while len(str(board)) <= scenario["minimumPathLength"]:
        project = project / "deep-segment-with-extra-length"
        board = project / f"{scenario['fileBase']}.kicad_pcb"
    try:
        project.mkdir(parents=True)
        board.write_text("(kicad_pcb)", encoding="utf-8")
    except OSError as exc:
        assert exc.errno is not None
        return

    cfg = KiCadMCPConfig(kicad_cli=fake_cli, workspace_root=workspace, project_dir=project)

    assert len(str(board)) > scenario["minimumPathLength"]
    assert cfg.resolve_within_project(board.name) == board.resolve()


def test_error_payload_masks_domain_shape() -> None:
    payload = error_payload(RuntimeError("boom"))

    assert payload == {
        "code": "INTERNAL_ERROR",
        "message": "boom",
        "hint": "Run doctor for diagnostics and retry with corrected configuration.",
        "retryable": False,
        "transient_class": "none",
        "retry_after_ms": None,
    }


def test_relative_subpath_blocks_absolute_path(tmp_path: Path) -> None:
    with pytest.raises(UnsafePathError):
        relative_subpath(tmp_path)


def test_error_payload_preserves_domain_error() -> None:
    payload = error_payload(KiCadNotRunningError("not reachable"))

    assert payload["code"] == "KICAD_NOT_RUNNING"
    assert payload["message"] == "not reachable"
    assert payload["retryable"] is True


def test_error_payload_falls_back_to_exception_name() -> None:
    payload = error_payload(RuntimeError())

    assert payload["message"] == "RuntimeError"


def test_resolve_repo_or_temp_allows_repo_and_temp_but_blocks_escape(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    inside_repo = repo_root / "artifact.json"
    inside_repo.write_text("{}", encoding="utf-8")

    assert resolve_repo_or_temp(inside_repo, repo_root=repo_root) == inside_repo.resolve()
    assert (
        resolve_repo_or_temp(tmp_path / "outside-temp.txt", repo_root=repo_root)
        == (tmp_path / "outside-temp.txt").resolve()
    )

    escaped_path = Path.home() / ".ssh" / "id_rsa"
    with pytest.raises(UnsafePathError):
        resolve_repo_or_temp(escaped_path, repo_root=repo_root)


def test_auto_discovery_ignores_stem_schematic_symlink_escape_without_workspace_root(
    tmp_path: Path, fake_cli: Path
) -> None:
    project = tmp_path / "demo"
    project.mkdir()
    (project / "demo.kicad_pro").touch()
    outside = tmp_path / "victim.kicad_sch"
    outside.write_text("(kicad_sch)\n", encoding="utf-8")
    link = project / "demo.kicad_sch"
    try:
        link.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"symlink unavailable: {exc}")

    cfg = KiCadMCPConfig(kicad_cli=fake_cli, project_dir=project)

    assert cfg.sch_file is None


def test_auto_discovery_pins_internal_schematic_symlink_target(
    tmp_path: Path, fake_cli: Path
) -> None:
    project = tmp_path / "demo"
    project.mkdir()
    (project / "demo.kicad_pro").touch()
    target = project / "actual.kicad_sch"
    target.write_text("(kicad_sch)\n", encoding="utf-8")
    link = project / "demo.kicad_sch"
    try:
        link.symlink_to(target.name)
    except OSError as exc:
        pytest.skip(f"symlink unavailable: {exc}")

    cfg = KiCadMCPConfig(kicad_cli=fake_cli, project_dir=project)

    assert cfg.sch_file == target.resolve()
    link.unlink()
    link.symlink_to(tmp_path / "later-victim.kicad_sch")
    assert cfg.sch_file == target.resolve()


def test_apply_project_rejects_active_file_symlink_escape_without_workspace_root(
    tmp_path: Path, fake_cli: Path
) -> None:
    project = tmp_path / "demo"
    project.mkdir()
    safe_schematic = project / "safe.kicad_sch"
    safe_schematic.write_text("(kicad_sch)\n", encoding="utf-8")
    outside = tmp_path / "victim.kicad_sch"
    outside.write_text("(kicad_sch)\n", encoding="utf-8")
    link = project / "demo.kicad_sch"
    try:
        link.symlink_to(outside)
    except OSError as exc:
        pytest.skip(f"symlink unavailable: {exc}")

    cfg = KiCadMCPConfig(kicad_cli=fake_cli, project_dir=project, sch_file=safe_schematic)
    before = (
        cfg.project_dir,
        cfg.project_file,
        cfg.pcb_file,
        cfg.sch_file,
        cfg.output_dir,
        cfg.project_dir_is_explicit,
    )

    with pytest.raises(UnsafePathError, match="escapes workspace root"):
        cfg.apply_project(project, sch_file=link, explicit=True)

    after = (
        cfg.project_dir,
        cfg.project_file,
        cfg.pcb_file,
        cfg.sch_file,
        cfg.output_dir,
        cfg.project_dir_is_explicit,
    )
    assert after == before


def test_path_safety_runtime_error_branches(tmp_path: Path) -> None:
    from unittest.mock import patch

    from kicad_mcp.path_safety import (
        assert_within,
        normalize_workspace_root,
        resolve_repo_or_temp,
        resolve_under,
    )

    with patch.object(Path, "expanduser", side_effect=RuntimeError("simulated expansion error")):
        with pytest.raises(UnsafePathError, match="Invalid workspace path"):
            normalize_workspace_root("some/path", fallback=tmp_path)

        with pytest.raises(UnsafePathError, match="Invalid path user expansion"):
            assert_within(tmp_path, tmp_path / "foo")

        with pytest.raises(UnsafePathError, match="Invalid path user expansion"):
            resolve_under(tmp_path, "foo")

        with pytest.raises(UnsafePathError, match="Invalid path user expansion"):
            resolve_repo_or_temp("foo", repo_root=tmp_path)


def test_child_sheet_links_preserve_portable_project_paths(tmp_path: Path) -> None:
    project = tmp_path / "Project with spaces"
    nested = project / "sub sheets"
    shared = project / "shared"
    nested.mkdir(parents=True)
    shared.mkdir()
    child = shared / "Güç kaynağı.kicad_sch"
    child.write_text("(kicad_sch)", encoding="utf-8")
    top = project / "top.kicad_sch"
    parent = nested / "controller.kicad_sch"
    assert resolve_child_sheet(project, top, "shared/Güç kaynağı.kicad_sch") == child.resolve()
    assert (
        resolve_child_sheet(project, parent, "../shared/Güç kaynağı.kicad_sch") == child.resolve()
    )
