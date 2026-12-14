"""Guard the opt-in macOS 10.0.9 genuine GUI/IPC qualification lane.

A passing CLI-only probe must never be mislabeled as real PCB Editor IPC.
"""

import re
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/kicad-10-0-7-macos-gui-ipc-qualification.yml"


def _workflow() -> dict[str, object]:
    # PyYAML safe_load treats the GitHub Actions on key as YAML 1.1 True.
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_opt_in_macos_runner_has_readonly_permissions_and_no_pr_trigger() -> None:
    data = _workflow()
    assert data[True] == {"workflow_dispatch": None}
    assert data["permissions"] == {"contents": "read"}
    assert data["concurrency"]["cancel-in-progress"] is False
    job = data["jobs"]["macos-stable-native-gui-ipc"]
    assert job["runs-on"] == "macos-15"
    assert job["timeout-minutes"] == 65


def test_official_signed_native_installer_has_no_fallback_to_host_kicad() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")
    assert "kicad-unified-universal-10.0.9.dmg" in source
    official_sources = re.findall(r"'(https://[^']+\.dmg)'", source)
    assert len(official_sources) == 2
    assert {urlsplit(url).hostname for url in official_sources} == {
        "kicad-downloads.s3.cern.ch",
        "mirrors.mit.edu",
    }
    assert {urlsplit(url).path for url in official_sources} == {
        "/osx/stable/kicad-unified-universal-10.0.9.dmg",
        "/kicad/osx/stable/kicad-unified-universal-10.0.9.dmg",
    }
    assert "codesign --verify --deep --strict" in source
    assert "Authority=.*KiCad" in source
    assert '"$cli" version' in source
    assert "'10.0.9'" in source
    assert "KICAD_MAC_CLI=$cli" in source
    assert "KICAD_MAC_PCB=$pcb" in source
    assert 'template="$app/Contents/SharedSupport/template/sym-lib-table"' in source
    assert 'template=$(find "$mount_dir" -name sym-lib-table' not in source
    assert "MCP symbols do not come from the signed mounted KiCad DMG" in source
    assert "symbolLibraryBinding" in source
    assert "from kicad_mcp.config import get_config" in source
    assert 'expected = Path(os.environ["KICAD_MAC_SYMBOLS"]).resolve()' in source
    assert "KICAD_CONFIG_HOME=" in source
    for name in ("sym-lib-table", "fp-lib-table", "design-block-lib-table"):
        assert name in source


def test_official_mac_dmg_sha256_pinned_to_signed_provenance_before_mount() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    signed_evidence = ROOT / (
        "docs/evidence/kicad-10-0-7/2026-10-11-macos-10-0-7-signed-native-gui-ipc.json"
    )
    import json

    report = json.loads(signed_evidence.read_text(encoding="utf-8"))
    digest = report["installerSha256"]
    assert report["installerSignature"] == "valid"
    assert report["verdict"] == "pass"
    assert len(digest) == 64

    installation = workflow.split(
        "- name: Install isolated signed official KiCad 10.0.9 from DMG", 1
    )[1].split("- name: Provision disposable KiCad 10 GUI profile", 1)[0]
    assert digest == "fbc27419b841a9a2a8b143b5875a87b8bd943ffcf487d53c78a8fb6d24c59e27"
    assert (
        "expected_sha256='1d4ee0a26649559b257616255f1efbfbf4094ebd3fe493bb72cf7a5a6a8ec742'"
        in installation
    )
    assert "--proto '=https' --proto-redir '=https' --tlsv1.2" in installation
    assert 'kicadVersion="10.0.9"' in installation
    assert 'actual_sha256="$(shasum -a 256 "$dmg" | cut -d " " -f1)"' in installation
    assert 'if [[ "$actual_sha256" != "$expected_sha256" ]]; then' in installation
    assert 'echo "Unexpected KiCad 10.0.9 DMG SHA-256" >&2' in installation
    assert "exit 1" in installation
    assert installation.index('test "$ok" = true && test -s "$dmg"') < installation.index(
        'actual_sha256="$(shasum -a 256'
    )
    assert installation.index(
        'if [[ "$actual_sha256" != "$expected_sha256" ]]'
    ) < installation.index('hdiutil attach "$dmg"')
    assert installation.index('hdiutil attach "$dmg"') < installation.index(
        "codesign --verify --deep --strict"
    )
    assert 'installerSha256=os.environ["KICAD_MAC_INSTALLER_SHA256"]' in installation
    assert 'export KICAD_MAC_INSTALLER_SHA256="$actual_sha256"' in installation


def test_gui_and_cli_both_mandatory_with_sanitized_evidence_only() -> None:
    source = WORKFLOW.read_text(encoding="utf-8")
    assert "KICAD_MCP_GUI_SMOKE_REQUIRED=1" in source
    assert "KICAD_GUI_SMOKE_PCB_ONLY=1" in source
    assert "tests/gui/test_kicad_gui_live_context.py" in source
    # A native fixture failure must not suppress real GUI testing or the
    # sanitized results: bash's default -e must be disabled around both.
    acceptance = source.split("name: Run native CLI and real KiCad PCB Editor GUI-IPC canaries", 1)[
        1
    ].split("name: Upload only bounded summary", 1)[0]
    assert acceptance.index("set +e") < acceptance.index("scripts/kicad_canary.py run")
    assert acceptance.index("gui_rc=$?") < acceptance.index("set -e")
    assert acceptance.index("set -e") < acceptance.index("failedFixtureIds=")
    assert "re.fullmatch" in acceptance
    assert "failedStepIds=" in acceptance
    assert '"differentialCases"' in acceptance
    assert '"nativeEqualsCustom"' in acceptance
    assert '"unavailable_authority_count"' in acceptance
    assert "scripts/kicad_canary.py run" in source
    assert 'out["testCount"]==2' in source
    assert 'out["failures"]==0' in source
    assert 'out["skips"]==0' in source
    assert 'out.get("nativeSteps")==32' in source
    assert 'out.get("differentialMatches")==5' in source
    assert 'out["verdict"]="pass" if success else "fail"' in source
    assert "if: always()" in source
    assert "summary.json" in source
    assert "artifacts/kicad-10-0-9-macos/summary.json" in source
    assert (
        "artifacts/kicad-10-0-9-macos/internal"
        not in source.split("name: Upload only bounded summary", maxsplit=1)[1].split(
            "name: Cleanup isolated macOS installation", maxsplit=1
        )[0]
    )
    assert "retention-days: 7" in source


def test_schematic_bom_real_gui_gate_is_mandatory_and_bounded() -> None:
    data = _workflow()
    steps = data["jobs"]["macos-stable-native-gui-ipc"]["steps"]
    names = [step.get("name") for step in steps]
    native = names.index("Run native CLI and real KiCad PCB Editor GUI-IPC canaries")
    bom = names.index("Require real macOS 10.0.9 Schematic Editor BOM Cancel acceptance")
    upload = names.index("Upload only bounded summary (never raw GUI logs)")
    assert native < bom < upload
    assert "continue-on-error" not in steps[bom]
    assert "scripts.kicad_107_macos_bom_gui" in steps[bom]["run"]
    assert "--expected-version 10.0.9" in steps[bom]["run"]
    paths = steps[upload]["with"]["path"]
    assert "artifacts/kicad-10-0-9-macos/summary.json" in paths
    assert "artifacts/kicad-10-0-9-macos/bom-gui.json" in paths
    assert "internal/" not in paths
