"""Primary stable native canary policy without importing or launching KiCad."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
INSTALLER = ROOT / "scripts/ci/install_kicad_10_0_9_noble.sh"


def _workflow(name: str) -> dict[object, Any]:
    result = yaml.safe_load((ROOT / ".github" / "workflows" / name).read_text())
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
    source = INSTALLER.read_text()
    assert "3a6e39b5031b4a144ae78f0fa4bbccb4aa347e8cb5d568f757faa14bc3379133" in source
    assert "352f002905cb9908d79c5514a2d2462e85ea5b8d6982b6bee8349d4d86ffc3b4" in source
    assert "https://mirrors.mit.edu/kicad/appimage/stable" in source
    assert "kicad-10.0.9-x86_64-lite.AppImage.tar" in source
    assert source.count("sha256sum --check --status") == 3
    assert source.index('"$archive_sha256"') < source.index("tar --no-same-owner")
    assert source.index('"$appimage_sha256"') < source.index("--appimage-extract")
    assert "Bundled KiCad CLI version is not exactly 10.0.9." in source


def test_109_installer_uses_version_matched_official_symbol_packer() -> None:
    source = INSTALLER.read_text()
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


def test_primary_gate_does_not_change_historical_compatibility_evidence() -> None:
    # A CI candidate is not global native/GUI/IPC qualification.
    matrix = yaml.safe_load((ROOT / "compatibility.yaml").read_text())
    assert matrix["kicad"]["latestVerified"] == "10.0.7"
    assert matrix["kicad10FeatureParity"]["baseline"] == "10.0.7"
    assert matrix["kicad10FeatureParity"]["candidatePatchReview"]["version"] == "10.0.7"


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


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("bash") is None, reason="GNU/Linux installer"
)
@pytest.mark.parametrize(
    ("scenario", "offsets", "published"),
    [
        ("resume", "0\n5\n", b"firstsecond"),
        ("no_range", "0\n5\n0\n", b"firstsecond"),
        ("exhausted", "0\n5\n0\n5\n", None),
        ("missing", "0\n0\n0\n0\n", None),
        ("fatal", "0\n0\n", None),
    ],
)
def test_interrupted_download_is_bounded_and_unverified_bytes_never_execute(
    tmp_path: Path, scenario: str, offsets: str, published: bytes | None
) -> None:
    # Model curl's partial output and exit status without external traffic.
    # No fixture can match the pinned production hash, so extraction must never run.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl = bin_dir / "curl"
    curl.write_text(
        """#!/bin/bash
set -euo pipefail
output=''
resume=false
while (( $# )); do
  case "$1" in
    --output) output="$2"; shift 2 ;;
    --continue-at) [[ "$2" == '-' ]]; resume=true; shift 2 ;;
    *) shift ;;
  esac
done
[[ -n "$output" ]]
size=0
[[ ! -f "$output" ]] || size=$(wc -c < "$output")
printf '%s\n' "$size" >> "$ATTEMPTS"
case "$SCENARIO" in
  missing) exit 22 ;;
  fatal) exit 60 ;;
  exhausted) printf first >> "$output"; exit 28 ;;
  resume|no_range)
    if [[ "$size" == 0 ]]; then
      if [[ "$SCENARIO" == no_range && $(wc -l < "$ATTEMPTS") == 3 ]]; then
        printf firstsecond > "$output"; exit 0
      fi
      printf first > "$output"; exit 28
    fi
    [[ "$resume" == true ]] || exit 99
    [[ "$SCENARIO" != no_range ]] || exit 33
    printf second >> "$output"; exit 0 ;;
esac
"""
    )
    curl.chmod(0o755)
    sleep = bin_dir / "sleep"
    sleep.write_text("#!/bin/bash\nexit 0\n")
    sleep.chmod(0o755)
    tar = bin_dir / "tar"
    tar.write_text('#!/bin/bash\ntouch "$TAR_MARKER"\nexit 99\n')
    tar.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": str(tmp_path),
        "SCENARIO": scenario,
        "ATTEMPTS": str(tmp_path / "attempts"),
        "TAR_MARKER": str(tmp_path / "tar-called"),
    }
    env.pop("KICAD10_ARCHIVE_SOURCE_FILE", None)
    env.pop("KICAD10_SYMBOL_ARCHIVE_SOURCE_FILE", None)
    bash = shutil.which("bash")
    assert bash is not None
    result = subprocess.run(
        [bash, str(INSTALLER)], env=env, capture_output=True, text=True, timeout=10, check=False
    )
    assert result.returncode != 0
    assert (tmp_path / "attempts").read_text() == offsets
    root = tmp_path / "kicad-10-0-9-appimage"
    archive = root / "kicad-10.0.9-x86_64-lite.AppImage.tar"
    if published is None:
        assert not archive.exists()
    else:
        assert archive.read_bytes() == published
        assert "archive SHA-256 mismatch" in result.stderr
    assert not list(root.glob("*.part.*"))
    assert not (tmp_path / "tar-called").exists()
