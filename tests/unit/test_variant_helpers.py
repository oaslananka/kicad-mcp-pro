from __future__ import annotations

import json

import pytest

from kicad_mcp.tools.variants import (
    _load_project_payload,
    _load_state,
    _project_state_from_payload,
    _render_variant_components,
    _variants_path,
    variant_apply_to_kicad_cli_args,
)


def test_load_project_payload_rejects_invalid_json(sample_project) -> None:
    project_file = sample_project / "demo.kicad_pro"
    project_file.write_text("{broken", encoding="utf-8")

    with pytest.raises(ValueError, match="valid JSON"):
        _load_project_payload(project_file)


def test_load_project_payload_rejects_non_object_root(sample_project) -> None:
    project_file = sample_project / "demo.kicad_pro"
    project_file.write_text('["not-an-object"]', encoding="utf-8")

    with pytest.raises(ValueError, match="JSON object"):
        _load_project_payload(project_file)


def test_load_state_falls_back_to_sidecar_when_no_project_file(
    sample_project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_file = sample_project / "demo.kicad_pro"
    project_file.unlink()
    monkeypatch.setenv("KICAD_MCP_PROJECT_DIR", str(sample_project))
    monkeypatch.setenv("KICAD_MCP_SCH_FILE", str(sample_project / "demo.kicad_sch"))

    state = _load_state()

    assert state["active_variant"] == "default"
    assert not _variants_path().exists()


def test_project_state_from_payload_returns_none_for_incomplete_section() -> None:
    assert _project_state_from_payload({}) is None
    assert _project_state_from_payload({"variants": {}}) is None


def test_variant_apply_to_kicad_cli_args_reads_active_variant_from_project(
    sample_project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_file = sample_project / "demo.kicad_pro"
    monkeypatch.setenv("KICAD_MCP_PROJECT_DIR", str(sample_project))
    monkeypatch.setenv("KICAD_MCP_PROJECT_FILE", str(project_file))
    monkeypatch.setenv("KICAD_MCP_SCH_FILE", str(sample_project / "demo.kicad_sch"))
    project_file.write_text(
        json.dumps(
            {
                "meta": {"version": 1},
                "variants": {
                    "default_variant": "default",
                    "active_variant": "lite",
                    "variants": {"default": {"overrides": {}}, "lite": {"overrides": {}}},
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    assert variant_apply_to_kicad_cli_args() == ["--variant", "lite"]
    with pytest.raises(ValueError, match="was not found"):
        variant_apply_to_kicad_cli_args("missing")


def test_variant_apply_to_kicad_cli_args_returns_empty_when_project_has_no_active_variant(
    sample_project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_file = sample_project / "demo.kicad_pro"
    monkeypatch.setenv("KICAD_MCP_PROJECT_DIR", str(sample_project))
    monkeypatch.setenv("KICAD_MCP_PROJECT_FILE", str(project_file))
    monkeypatch.setenv("KICAD_MCP_SCH_FILE", str(sample_project / "demo.kicad_sch"))
    project_file.write_text(
        json.dumps(
            {
                "meta": {"version": 1},
                "variants": {
                    "default_variant": "",
                    "active_variant": " ",
                    "variants": {"default": {"overrides": {}}},
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    assert variant_apply_to_kicad_cli_args() == []


class _FakeConfig:
    kicad_cli = None


def _patch_variant_args_dependencies(
    monkeypatch: pytest.MonkeyPatch,
    variant_args: list[str],
    *,
    supports_cli_variant: bool,
) -> None:
    from kicad_mcp.discovery import CliCapabilities

    monkeypatch.setattr(
        "kicad_mcp.tools.export.variant_apply_to_kicad_cli_args",
        lambda variant_name=None: list(variant_args),
    )
    monkeypatch.setattr("kicad_mcp.tools.export.get_config", _FakeConfig)
    monkeypatch.setattr(
        "kicad_mcp.tools.export.get_cli_capabilities",
        lambda _cli: CliCapabilities(
            version="KiCad 9.0.7", supports_cli_variant=supports_cli_variant
        ),
    )


def test_active_variant_args_raises_when_cli_lacks_variant_support(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit non-default variants must fail loudly on pre-KiCad-10 CLIs.

    Silently dropping the flag would cause a requested variant (e.g. ``lite``)
    to manufacture as the default board, which is a correctness footgun.
    """
    from kicad_mcp.tools.export import _active_variant_args

    _patch_variant_args_dependencies(monkeypatch, ["--variant", "lite"], supports_cli_variant=False)

    with pytest.raises(ValueError, match="does not support --variant"):
        _active_variant_args()


def test_active_variant_args_suppresses_synthetic_default_on_old_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The synthetic ``default`` variant adds no overrides, so dropping it is safe."""
    from kicad_mcp.tools.export import _active_variant_args

    _patch_variant_args_dependencies(
        monkeypatch, ["--variant", "default"], supports_cli_variant=False
    )

    assert _active_variant_args() == []


def test_active_variant_args_forwards_variant_on_new_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """KiCad-10 CLIs accept ``--variant``, so the flag must pass through."""
    from kicad_mcp.tools.export import _active_variant_args

    _patch_variant_args_dependencies(monkeypatch, ["--variant", "lite"], supports_cli_variant=True)

    assert _active_variant_args() == ["--variant", "lite"]


def test_render_variant_components_merges_unknown_override_reference(
    sample_project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KICAD_MCP_PROJECT_DIR", str(sample_project))
    monkeypatch.setenv("KICAD_MCP_SCH_FILE", str(sample_project / "demo.kicad_sch"))
    state = {
        "default_variant": "default",
        "active_variant": "default",
        "variants": {
            "default": {
                "overrides": {
                    "U99": {"enabled": False, "value": "ALT", "footprint": "Package:Test"}
                }
            }
        },
    }

    rendered = _render_variant_components(state, "default")

    assert "U99" in rendered
    assert rendered["U99"]["enabled"] is False


@pytest.mark.parametrize(
    "args, expected",
    [
        (["--variant", "lite"], "lite"),
        (["--variant", "default"], "default"),
        ([], "default"),
    ],
)
def test_manufacturing_variant_pins_effective_selection(
    monkeypatch: pytest.MonkeyPatch, args: list[str], expected: str
) -> None:
    from kicad_mcp.tools.export import _resolve_manufacturing_variant

    monkeypatch.setattr(
        "kicad_mcp.tools.export.variant_apply_to_kicad_cli_args",
        lambda requested: args,
    )
    verified = []
    monkeypatch.setattr("kicad_mcp.tools.export.require_verified_assembly_variant", verified.append)
    assert _resolve_manufacturing_variant(None) == expected
    assert verified == [expected]


@pytest.mark.parametrize("name", ["default", "lite"])
def test_manufacturing_variant_refuses_unverified_overrides(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    from kicad_mcp.tools import variants

    state = {"variants": {name: {"overrides": {"R1": {"enabled": False}}}}}
    monkeypatch.setattr(variants, "_load_state", lambda: state)
    with pytest.raises(ValueError, match="not verified by native KiCad"):
        variants.require_verified_assembly_variant(name)
    state["variants"][name]["overrides"].clear()
    variants.require_verified_assembly_variant(name)


def test_manufacturing_variant_rejects_case_aliases(monkeypatch: pytest.MonkeyPatch) -> None:
    from kicad_mcp.tools import variants

    state = {"variants": {name: {"overrides": {}} for name in ("lite", "LITE")}}
    monkeypatch.setattr(variants, "_load_state", lambda: state)
    for name in state["variants"]:
        with pytest.raises(ValueError, match="Ambiguous native variant"):
            variants.require_verified_assembly_variant(name)
