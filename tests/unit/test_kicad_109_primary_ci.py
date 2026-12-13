"""Primary stable native canary policy without importing or launching KiCad."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "scripts/ci/install_kicad_10_0_9_noble.sh"


def _workflow(name: str) -> dict[object, Any]:
    result = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"))
    assert isinstance(result, dict)
    return result


def test_109_is_primary_pr_native_lane_and_106_remains_nonblocking() -> None:
    workflow = _workflow("kicad-live-e2e.yml")
    events = workflow.get("on", workflow.get(True))
    assert isinstance(events, dict)
    assert "pull_request" in events
    assert "scripts/ci/install_kicad_10_0_9_noble.sh" in events["pull_request"]["paths"]
    primary = workflow["jobs"]["kicad-10-0-9-primary-canary"]
    assert primary["runs-on"] == "ubuntu-24.04"
    assert primary.get("if") is None
    steps = [step.get("run", "") for step in primary["steps"]]
    assert "bash scripts/ci/install_kicad_10_0_9_noble.sh" in steps
    assert any('test "$(kicad-cli version)" = "10.0.9"' in step for step in steps)
    assert any(
        "scripts/kicad_canary.py run" in step and "--kicad-range 10.0.x" in step for step in steps
    )
    assert any(
        "kicad-10-0-9-primary-canary" == step.get("with", {}).get("name")
        for step in primary["steps"]
    )
    legacy = workflow["jobs"]["kicad-10-0-6-canary"]
    assert legacy["runs-on"] == "ubuntu-22.04"
    assert legacy["if"] == "github.event_name == 'workflow_dispatch'"
    bootstrap_legacy = _workflow("dev-bootstrap.yml")["jobs"]["kicad-canary"]
    assert bootstrap_legacy["if"] == "github.event_name == 'workflow_dispatch'"


def test_109_installer_pins_official_archive_and_appimage_hashes() -> None:
    source = INSTALLER.read_text(encoding="utf-8")
    assert "3a6e39b5031b4a144ae78f0fa4bbccb4aa347e8cb5d568f757faa14bc3379133" in source
    assert "352f002905cb9908d79c5514a2d2462e85ea5b8d6982b6bee8349d4d86ffc3b4" in source
    assert "https://mirrors.mit.edu/kicad/appimage/stable" in source
    assert "kicad-10.0.9-x86_64-lite.AppImage.tar" in source
    assert source.count("sha256sum --check --status") == 3
    assert source.index('"$archive_sha256"') < source.index("tar --no-same-owner")
    assert source.index('"$appimage_sha256"') < source.index("--appimage-extract")
    assert "Bundled KiCad CLI version is not exactly 10.0.9." in source


def test_109_installer_uses_version_matched_official_symbol_packer() -> None:
    source = INSTALLER.read_text(encoding="utf-8")
    assert "63659d9742145fe38f5a04081971d3ca3944c313" in source
    assert "78bb31698b411585fb80a9b9ab74b0feb45d0458305a5a35a82a25b835404f8b" in source
    assert "gitlab.com/kicad/libraries/kicad-symbols/-/archive/" in source
    assert "-DKICAD_PACK_SYM_LIBRARIES=ON" in source
    assert "--target pack_symbols" in source
    assert "KICAD_MCP_SYMBOL_LIBRARY_DIR" in source
    assert "KICAD_SYMBOL_DIR" in source
    assert "KICAD_CANARY_KICAD_CLI" in source
    assert source.index('"$symbols_archive_sha256"') < source.index(
        "tar --no-same-owner --no-same-permissions -xzf"
    )


def test_current_patch_qualification_preserves_historical_and_blocked_evidence() -> None:
    # Promotion requires independent cross-platform evidence, not only a CI lane.
    matrix = yaml.safe_load((ROOT / "compatibility.yaml").read_text(encoding="utf-8"))
    parity = matrix["kicad10FeatureParity"]
    assert matrix["kicad"]["latestVerified"] == parity["baseline"] == "10.0.9"
    assert parity["candidatePatchReview"]["version"] == "10.0.7"
    current = parity["currentPatchReview"]
    assert current["version"] == parity["baseline"]
    assert current["scope"] == "existing-supported-surfaces-only"
    platforms = current["platforms"]
    assert set(platforms) == {"linux", "windows", "macos"}
    for evidence in platforms.values():
        assert evidence["nativeSteps"] == 32
        assert evidence["semanticMatches"] == 5
        assert evidence["guiTests"] == 2
        assert evidence["nativeRun"].startswith("https://github.com/")
        assert evidence["nativeArtifactId"] > 0
    assert platforms["macos"]["companionLive"] is True
    assert platforms["macos"]["bomCancelQualified"] is True
    assert current["expandedIpcWrappers"] == "blocked-native-update-semantics"
    assert parity["surfaces"]["ipc"]["ipc_107_expanded_objects"]["status"] == "blocked"
    assert parity["surfaces"]["importers"]["allegro"]["status"] == "blocked"


def test_109_installer_has_second_official_mirror_without_weakening_verification() -> None:
    """An offline primary mirror cannot turn a transient outage into false test failure."""
    source = INSTALLER.read_text(encoding="utf-8")
    assert "readonly base_url='https://mirrors.mit.edu/kicad/appimage/stable'" in source
    assert (
        "readonly fallback_base_url='https://kicad-downloads.s3.cern.ch/appimage/stable'" in source
    )
    assert "if ! download_archive" in source
    assert "trap" in source and 'rm -f -- "$partial"' in source
    assert '"$fallback_base_url/$archive_name"' in source
    assert source.index('"$fallback_base_url/$archive_name"') < source.index(
        '"$archive_sha256" "$archive" | sha256sum --check --status'
    )
    assert source.count("sha256sum --check --status") == 3
    assert source.count("--proto '=https' --tlsv1.2") == 1


def test_download_regression_runs_in_required_workflow_policy() -> None:
    workflow = _workflow("ci.yml")
    steps = workflow["jobs"]["workflow-policy"]["steps"]
    assert any(step.get("run") == "bash scripts/ci/test_kicad_109_download.sh" for step in steps)
