"""Regression gates for the dual-supported Node 24/26 LTS migration (#1643)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from scripts.dev_environment import load_toolchain_contract

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = load_toolchain_contract(ROOT)
NODE26 = CONTRACT.node_version
PNPM = CONTRACT.pnpm_version
NODE24_RANGE = ">=24.24.0 <25"
NODE26_RANGE = f">={NODE26} <27"
DUAL_ENGINE = f"{NODE24_RANGE} || {NODE26_RANGE}"
COREPACK_WORKFLOWS = (
    "ci.yml",
    "prepare-protocol-schemas.yml",
    "publish-protocol-schemas.yml",
    "regression-zoo.yml",
    "release.yml",
)


def _package(path: str) -> dict:
    return json.loads((ROOT / path / "package.json").read_text(encoding="utf-8"))


def test_node26_bootstrap_is_exact_and_matches_verified_release_archives() -> None:
    assert (ROOT / ".node-version").read_text(encoding="utf-8").strip() == NODE26
    for arch, target in (("x86_64", "linux-x64"), ("aarch64", "linux-arm64")):
        artifact = CONTRACT.downloads[arch]["node"]
        assert artifact.url == f"https://nodejs.org/dist/v{NODE26}/node-v{NODE26}-{target}.tar.xz"


@pytest.mark.parametrize(
    "location",
    (
        "",
        "packages/protocol-schemas",
        "packages/kicad-fixtures",
        "apps/cloud",
    ),
)
def test_node_engine_supports_patched_24_and_26_but_not_25(location: str) -> None:
    package = _package(location)
    assert package["engines"]["node"] == DUAL_ENGINE


def test_runtime_compatibility_metadata_matches_root_engine() -> None:
    matrix = yaml.safe_load((ROOT / "compatibility.yaml").read_text(encoding="utf-8"))
    assert matrix["node"]["range"] == DUAL_ENGINE
    assert matrix["node"]["primary"] == "26.x"
    assert f"Node.js {NODE26}" in (ROOT / "docs/development/reproducible-bootstrap.md").read_text(
        encoding="utf-8"
    )


def test_root_package_scripts_do_not_require_bundled_corepack() -> None:
    scripts = _package("")["scripts"]
    for script_name, script in scripts.items():
        assert "corepack pnpm" not in script, script_name
    assert _package("")["packageManager"] == f"pnpm@{PNPM}"


@pytest.mark.parametrize("name", COREPACK_WORKFLOWS)
def test_ci_and_release_bootstrap_exact_pnpm_without_corepack(name: str) -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"))
    for job_name, job in workflow["jobs"].items():
        steps = job.get("steps", [])
        running_pnpm = [
            i for i, step in enumerate(steps) if re.search(r"\bpnpm\b", str(step.get("run", "")))
        ]
        if not running_pnpm:
            continue
        assert all("corepack" not in str(step.get("run", "")) for step in steps), (name, job_name)
        assert all(
            "npm install --global pnpm@" not in str(step.get("run", "")) for step in steps
        ), (name, job_name)
        installed = [
            i
            for i, step in enumerate(steps)
            if str(step.get("uses", "")).startswith("pnpm/action-setup@")
        ]
        assert len(installed) == 1, (name, job_name)
        setup = steps[installed[0]]
        assert setup["uses"].startswith("pnpm/action-setup@"), (
            name,
            job_name,
        )
        assert str(setup["with"]["version"]) == PNPM, (name, job_name)
        assert setup["with"]["run_install"] is False, (name, job_name)
        assert installed[0] < min(running_pnpm), (name, job_name)
        assert any("actions/setup-node@" in str(step.get("uses", "")) for step in steps), (
            name,
            job_name,
        )


def test_cloud_ci_uses_pinned_node26_and_preserves_postgres_contract() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/cloud-ci.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["cloud"]
    node_step = next(s for s in job["steps"] if "actions/setup-node@" in str(s.get("uses", "")))
    assert node_step["with"]["node-version-file"] == ".node-version"
    assert "postgres" in job["services"]


def test_cloud_oci_stages_share_node26_multiarchitecture_index() -> None:
    dockerfile = (ROOT / "apps/cloud/Dockerfile").read_text(encoding="utf-8")
    images = dict(
        (stage, image)
        for image, stage in re.findall(r"^FROM (\S+) AS (build|runtime)$", dockerfile, re.M)
    )
    assert re.fullmatch(r"node:26-trixie-slim@sha256:[0-9a-f]{64}", images["build"])
    assert images["runtime"] == images["build"]
    assert "HEALTHCHECK" in dockerfile
    assert "USER node" in dockerfile


def test_cloud_ci_keeps_patched_node24_runtime_compatibility_lane() -> None:
    workflow = yaml.safe_load((ROOT / ".github/workflows/cloud-ci.yml").read_text(encoding="utf-8"))
    job = workflow["jobs"]["node24-compat"]
    assert job["runs-on"] == "ubuntu-24.04"
    assert "postgres" in job["services"]
    steps = job["steps"]
    node_step = next(step for step in steps if "actions/setup-node@" in str(step.get("uses", "")))
    assert str(node_step["with"]["node-version"]).startswith("24.")
    cloud = next(step for step in steps if step.get("working-directory") == "apps/cloud")
    assert "npm run check" in cloud["run"]
    sdk = next(
        step
        for step in steps
        if step.get("working-directory") == "integrations/chatgpt-app/apps-sdk"
    )
    assert "npm run test:smoke" in sdk["run"]


@pytest.mark.parametrize(
    "path",
    (
        "Taskfile.yml",
        "CONTRIBUTING.md",
        "apps/cloud/README.md",
        "compatibility.yaml",
        "docs/agents/mcpb.md",
        "docs/compatibility/kicad-10-0-4-feature-parity.md",
        "docs/compatibility/kicad-10-0-5-feature-parity.md",
        "docs/compatibility/kicad-10-0-6-feature-parity.md",
        "docs/compatibility/kicad-10-0-7-feature-parity.md",
        "docs/compatibility/kicad-10-to-11-migration.md",
        "docs/development/roadmap-2026.md",
        "docs/mcp/transport.md",
        "docs/openssf-best-practices.md",
        "docs/registry.md",
        "docs/release.md",
        "docs/security/github-actions-policy.md",
        "docs/submission/openai-mcp-registry.md",
        "docs/tutorials/getting-started.md",
        "docs/workflow-security.md",
        "packages/protocol-schemas/README.md",
    ),
)
def test_live_contributor_entrypoints_do_not_require_bundled_corepack(path: str) -> None:
    content = (ROOT / path).read_text(encoding="utf-8")
    assert "corepack pnpm" not in content
    assert "corepack enable" not in content


def test_contributing_setup_pins_supported_node_and_package_manager() -> None:
    contributor_guide = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert f"Node.js {NODE26}" in contributor_guide
    assert "Node.js 24.24.0" in contributor_guide
    assert "npm install --global pnpm@11.28.6" in contributor_guide
    cloud_guide = (ROOT / "apps/cloud/README.md").read_text(encoding="utf-8")
    assert "Node.js 24 or newer" not in cloud_guide
    assert f"Node.js {NODE26}" in cloud_guide
