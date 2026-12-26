"""The released Windows installer is the file that was installed and uninstalled."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def test_release_builds_the_tag_through_the_tested_workflow_without_write_access() -> None:
    jobs = _workflow("publish-windows-installer.yml")["jobs"]
    build = jobs["installer"]
    assert build["uses"] == "./.github/workflows/windows-desktop.yml"
    assert build["with"]["ref"].startswith("refs/tags/")
    assert build["permissions"] == {"contents": "read"}
    assert jobs["publish"]["needs"] == "installer"

    reusable = _workflow("windows-desktop.yml")
    steps = reusable["jobs"]["installer"]["steps"]
    # PyYAML reads GitHub's "on" key as the boolean True.
    assert reusable[True]["workflow_call"]["inputs"]["ref"]["required"] is True
    assert steps[0]["with"]["ref"] == "${{ inputs.ref }}"
    assert steps[1]["with"]["enable-cache"] is False
    names = [step["name"] for step in steps]
    assert names.index("Install, start check and uninstall") < names.index("Keep the installer")


def test_only_the_expected_installer_is_attested_and_attached() -> None:
    workflow = (WORKFLOWS / "publish-windows-installer.yml").read_text(encoding="utf-8")
    assert 'test "$(ls -A)" = "KiCadMcpPro-Setup-${VERSION}.exe"' in workflow
    assert "subject-checksums: release-assets/windows/KiCadMcpPro-Setup-SHA256SUMS.txt" in workflow
    assert workflow.index("Attest Windows installer") < workflow.index("Attach Windows installer")


def test_release_please_moves_the_cloud_download_to_the_new_version() -> None:
    config = json.loads((ROOT / "release-please-config.json").read_text(encoding="utf-8"))
    path = "apps/cloud/src/windows-installer.ts"
    assert {"type": "generic", "path": path} in config["packages"]["."]["extra-files"]
    assert "x-release-please-version" in (ROOT / path).read_text(encoding="utf-8")
