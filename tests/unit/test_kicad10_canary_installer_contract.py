"""Pinned KiCad 10 canary installer: static supply-chain and workflow contracts."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/ci/install_kicad_10_0_6_appimage.sh"
WORKFLOWS = (
    ("kicad-live-e2e.yml", "Install KiCad 10.0.x CLI"),
    ("dev-bootstrap.yml", "Install KiCad 10.0.6 CLI"),
)


def test_workflows_use_the_same_pinned_installer() -> None:
    for name, step_name in WORKFLOWS:
        workflow = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
        steps = [
            step
            for job in workflow["jobs"].values()
            for step in job.get("steps", [])
            if step.get("name") == step_name
        ]
        assert len(steps) == 1
        assert steps[0]["run"] == "bash scripts/ci/install_kicad_10_0_6_appimage.sh"
        assert "sudo" not in steps[0]["run"]


def test_installer_only_changes_trigger_both_canary_workflows() -> None:
    for name, _ in WORKFLOWS:
        workflow = yaml.safe_load((ROOT / ".github/workflows" / name).read_text())
        triggers = workflow.get("on", workflow.get(True))
        for event in ("pull_request", "push"):
            assert "scripts/ci/install_kicad_10_0_6_appimage.sh" in triggers[event]["paths"]


def test_download_archive_and_executable_have_independent_pinned_sha256() -> None:
    source = SCRIPT.read_text()
    hashes = dict(re.findall(r"readonly (archive_sha256|appimage_sha256)='([a-f0-9]{64})'", source))
    assert set(hashes) == {"archive_sha256", "appimage_sha256"}
    assert hashes["archive_sha256"] != hashes["appimage_sha256"]
    assert source.count("sha256sum --check --status") == 3
    assert "base_url='https://mirrors.mit.edu/kicad/appimage/stable'" in source
    assert "--proto '=https'" in source


def test_member_validation_precedes_extraction_and_runtime_execution() -> None:
    source = SCRIPT.read_text()
    member_check = source.index('"$(tar -tf "$archive")" != "$appimage_name"')
    extraction = source.index("tar --no-same-owner --no-same-permissions -xf")
    archive_hash = source.index('"$archive_sha256" "$archive" | sha256sum')
    executable_hash = source.index('"$appimage_sha256" "$appimage" | sha256sum')
    runtime = source.index('"$appimage" --appimage-extract')
    assert archive_hash < member_check < extraction < executable_hash < runtime


def test_version_and_native_footprint_assets_are_checked_before_ci_export() -> None:
    source = SCRIPT.read_text()
    assert "\"$($cli version)\" != '10.0.6'" in source
    assert "Device.kicad_symdir" in source
    assert "Resistor_SMD.pretty" in source
    assert source.index('"$($cli version)"') < source.index('>> "$GITHUB_PATH"')
    assert "KICAD_CANARY_KICAD_CLI" in source
    assert "KICAD_SYMBOL_DIR" in source
    assert "KICAD10_SYMBOL_DIR" in source
    assert "KICAD_MCP_SYMBOL_LIBRARY_DIR" in source


def test_exact_kicad_10_0_6_symbol_commit_and_official_packer_are_required() -> None:
    source = SCRIPT.read_text()
    assert "7800d91437ce44e2ed0928f2ad31a287457b8a68" in source
    assert "f7384548a683c34076d82469c56bb0eb0ffdb7c50774d87af8463fddb80e152e" in source
    assert "https://gitlab.com/kicad/libraries/kicad-symbols/-/archive/" in source
    assert "--target pack_symbols" in source
    assert "-DKICAD_PACK_SYM_LIBRARIES=ON" in source
    assert source.index('"$symbols_archive_sha256"') < source.index(
        "tar --no-same-owner --no-same-permissions -xzf"
    )
    assert source.index("--target pack_symbols") < source.index("KICAD_SYMBOL_DIR=%s")


@pytest.mark.skipif(os.name != "posix" or shutil.which("bash") is None, reason="POSIX installer")
@pytest.mark.parametrize(
    ("scenario", "offsets", "published"),
    [
        ("resume", "0\n5\n", b"firstsecond"),
        ("no_range", "0\n5\n0\n", b"firstsecond"),
        ("exhausted", "0\n5\n10\n15\n", None),
        ("missing", "0\n0\n0\n0\n", None),
        ("fatal", "0\n", None),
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
        [bash, str(SCRIPT)], env=env, capture_output=True, text=True, timeout=10, check=False
    )
    assert result.returncode != 0
    assert (tmp_path / "attempts").read_text() == offsets
    root = tmp_path / "kicad-10-0-6-appimage"
    archive = root / "kicad-10.0.6-x86_64-lite.AppImage.tar"
    if published is None:
        assert not archive.exists()
    else:
        assert archive.read_bytes() == published
        assert "archive SHA-256 mismatch" in result.stderr
    assert not list(root.glob("*.part.*"))
    assert not (tmp_path / "tar-called").exists()
