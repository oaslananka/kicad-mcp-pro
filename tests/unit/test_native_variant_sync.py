"""Native variant reconciliation refusal and preservation tests."""

from pathlib import Path

import pytest

from kicad_mcp.ir.circuit_ir import NativeSymbolInstance
from kicad_mcp.tools import pcb
from kicad_mcp.tools.native_variant_sync import (
    apply_native_dnp_updates,
    plan_native_dnp_updates,
)
from kicad_mcp.tools.schematic import SchematicFileRevision
from kicad_mcp.utils.sexpr import iter_root_children

ROOT = "10000000-0000-4000-8000-000000000001"
SHEET = "10000000-0000-4000-8000-000000000002"
SYMBOL = "10000000-0000-4000-8000-000000000003"
FOOTPRINT = "20000000-0000-4000-8000-000000000001"
PATH = f"/{ROOT}/{SHEET}"
LINK = f"/{SHEET}/{SYMBOL}"
DNP = '(variant (name "lite") (dnp yes))'


def _source(tmp_path: Path, override: str = DNP, project: str = "main", extra: str = ""):
    file = tmp_path / "main.kicad_sch"
    file.write_text(
        f'(kicad_sch (symbol (uuid "{SYMBOL}") (instances (project "{project}" '
        f'(path "{PATH}" (reference "R1") {override}) {extra}))))',
        encoding="utf-8",
    )
    return [SchematicFileRevision.capture(file)]


def _component():
    return {
        "reference": "R1",
        "footprint": "Lib:R",
        "native_instance": NativeSymbolInstance(PATH, "/child/", (SYMBOL,)),
    }


def _entry(override: str = "", link: str = LINK, stamp: str = FOOTPRINT):
    return {
        "name": "Lib:R",
        "board_only": False,
        "block": (
            f'(footprint "Lib:R" (uuid "{stamp}") (path "{link}") '
            f'(attr smd) (at 10 20 45) (pad "1" smd rect (net 1 "A")) {override})'
        ),
    }


@pytest.mark.parametrize("override", [DNP, DNP.replace("yes", "no")])
def test_dnp_plan_and_removal_preserve_other_fields(tmp_path: Path, override: str) -> None:
    entry = _entry()
    expected = {"lite": "yes" in override}
    assert plan_native_dnp_updates(_source(tmp_path, override), [_component()], {"R1": entry}) == {
        "R1": expected
    }
    original = entry["block"]
    entry["block"] = apply_native_dnp_updates(original, expected)
    assert override in entry["block"]
    assert plan_native_dnp_updates(_source(tmp_path, override), [_component()], {"R1": entry}) == {}
    assert plan_native_dnp_updates(_source(tmp_path, ""), [_component()], {"R1": entry}) == {
        "R1": {}
    }
    restored = apply_native_dnp_updates(entry["block"], {})
    assert "variant" not in restored
    assert list(iter_root_children(restored)) == list(iter_root_children(original))


@pytest.mark.parametrize(
    ("project", "override", "extra", "match"),
    [
        ("other", DNP, "", "different project"),
        ("main", DNP, f'(path "{PATH}" (reference "R1"))', "Ambiguous"),
        ("main", DNP + DNP, "", "Duplicate"),
        ("main", '(variant (name "lite") (field (name "Value") (value "2k")))', "", "Unsupported"),
        ("main", '(variant (name "lite") (dnp maybe))', "", "Unsupported"),
    ],
)
def test_ambiguous_or_unsupported_source_refused(
    tmp_path: Path, project: str, override: str, extra: str, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        plan_native_dnp_updates(
            _source(tmp_path, override, project, extra), [_component()], {"R1": _entry()}
        )


@pytest.mark.parametrize(
    "reason",
    [
        "missing",
        "mechanical",
        "wrong_link",
        "wrong_package",
        "uuid",
        "duplicate_path",
        "duplicate_uuid",
        "flat",
        "multiunit",
        "unsupported_board",
    ],
)
def test_unverified_board_identity_refused(tmp_path: Path, reason: str) -> None:
    component = _component()
    entry = _entry()
    existing = {"R1": entry}
    if reason == "missing":
        existing.clear()
    elif reason == "mechanical":
        entry["board_only"] = True
    elif reason == "wrong_link":
        entry["block"] = entry["block"].replace(LINK, "/wrong")
    elif reason == "wrong_package":
        entry["name"] = "Lib:Other"
    elif reason == "uuid":
        entry["block"] = entry["block"].replace(FOOTPRINT, "invalid")
    elif reason == "duplicate_path":
        existing["R2"] = _entry(stamp=ROOT)
    elif reason == "duplicate_uuid":
        existing["R2"] = _entry(link="/other")
    elif reason == "flat":
        component.pop("native_instance")
    elif reason == "multiunit":
        component["native_instance"] = NativeSymbolInstance(PATH, "/child/", (SYMBOL, ROOT))
    else:
        entry["block"] = _entry('(variant (name "lite") (field (name "Value") (value "2k")))')[
            "block"
        ]
    with pytest.raises(ValueError, match="variant"):
        plan_native_dnp_updates(_source(tmp_path), [component], existing)


@pytest.mark.parametrize("reason", ["no_record", "wrong_project", "duplicate_empty", "wrong_ref"])
def test_stale_override_removal_requires_unique_saved_source(tmp_path: Path, reason: str) -> None:
    revisions = _source(tmp_path, "")
    file = revisions[0].path
    content = file.read_text(encoding="utf-8")
    if reason == "no_record":
        content = f'(kicad_sch (symbol (uuid "{SYMBOL}")))'
    elif reason == "wrong_project":
        content = content.replace('(project "main"', '(project "other"')
    elif reason == "duplicate_empty":
        content = content.replace(
            f'(path "{PATH}" (reference "R1") )',
            f'(path "{PATH}" (reference "R1")) (path "{PATH}" (reference "R1"))',
        )
    else:
        content = content.replace('(reference "R1")', '(reference "R2")')
    file.write_text(content, encoding="utf-8")
    revisions = [SchematicFileRevision.capture(file)]
    entry = _entry(DNP)
    snapshot = entry["block"]
    with pytest.raises(ValueError, match="variant"):
        plan_native_dnp_updates(revisions, [_component()], {"R1": entry})
    assert entry["block"] == snapshot


def test_failed_variant_board_publish_preserves_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    revisions = _source(tmp_path)
    entry = _entry()
    entry["block"] = entry["block"][:-1] + ' (property "Reference" "R1"))'
    board = tmp_path / "main.kicad_pcb"
    original = f"(kicad_pcb (version 20260101) {entry['block']})\n"
    board.write_text(original, encoding="utf-8")
    original_bytes = board.read_bytes()
    original_source = revisions[0].path.read_bytes()
    desired = plan_native_dnp_updates(revisions, [_component()], {"R1": entry})
    updates = {"R1": apply_native_dnp_updates(entry["block"], desired["R1"])}
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)

    def fail_replace(staged: Path, destination: Path, baseline: bytes) -> None:
        assert destination == board
        assert baseline == original_bytes
        assert DNP in staged.read_text(encoding="utf-8")
        raise OSError("simulated variant publication failure")

    monkeypatch.setattr(pcb, "replace_if_unchanged", fail_replace)
    with pytest.raises(OSError, match="simulated variant publication failure"):
        pcb._apply_pcb_sync_changes(
            pcb.SyncPcbFromSchematicInput(auto_place=False),
            [],
            {},
            updates,
            expected_content=pcb._normalize_board_content(original),
            source_revisions=revisions,
        )
    assert board.read_bytes() == original_bytes
    assert revisions[0].path.read_bytes() == original_source
    assert set(tmp_path.iterdir()) == {board, revisions[0].path}


@pytest.mark.parametrize(
    "body",
    [
        f'(symbol (uuid "{SYMBOL}") {DNP})',
        f'(symbol (uuid "{SYMBOL}") (instances {DNP}))',
        f'(symbol (uuid "{SYMBOL}") (instances (project "main" {DNP})))',
        f'(symbol (uuid "{SYMBOL}") (instances (project main '
        f'(path "{PATH}" (reference "R1") {DNP}))))',
        f'(symbol (uuid "{SYMBOL}") (instances (project "main" '
        f'(path "{PATH}" (reference R1) {DNP}))))',
        f'(symbol (instances (project "main" (path "{PATH}" (reference "R1") {DNP}))))',
    ],
)
def test_malformed_native_variant_location_or_identity_refused(tmp_path: Path, body: str) -> None:
    file = tmp_path / "main.kicad_sch"
    file.write_text(f"(kicad_sch {body})", encoding="utf-8")
    with pytest.raises(ValueError, match="variant"):
        plan_native_dnp_updates(
            [SchematicFileRevision.capture(file)], [_component()], {"R1": _entry()}
        )


def test_duplicate_native_symbol_record_refused(tmp_path: Path) -> None:
    revisions = _source(tmp_path)
    file = revisions[0].path
    content = file.read_text(encoding="utf-8")
    symbol = next(node for tag, node in iter_root_children(content) if tag == "symbol")
    file.write_text(content[:-1] + symbol + ")", encoding="utf-8")
    with pytest.raises(ValueError, match="Ambiguous native variant instance"):
        plan_native_dnp_updates(
            [SchematicFileRevision.capture(file)], [_component()], {"R1": _entry()}
        )


def test_no_variant_does_not_require_new_identity_contract() -> None:
    assert plan_native_dnp_updates([], [], {"R1": _entry()}) == {}


def test_noncanonical_footprint_stamp_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Noncanonical native variant"):
        plan_native_dnp_updates(
            _source(tmp_path), [_component()], {"R1": _entry(stamp=FOOTPRINT.replace("-", ""))}
        )


@pytest.mark.parametrize("location", ["schematic", "pcb"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("conflicting", [False, True])
def test_native_variant_case_aliases_are_ambiguous(
    tmp_path: Path, location: str, reverse: bool, conflicting: bool
) -> None:
    alias = '(variant (name "Lite") (dnp no))' if conflicting else DNP.replace("lite", "Lite")
    records = [DNP, alias]
    if reverse:
        records.reverse()
    duplicate = " ".join(records)
    revisions = _source(tmp_path, duplicate if location == "schematic" else DNP)
    entry = _entry(duplicate if location == "pcb" else "")
    snapshot = entry["block"]
    with pytest.raises(ValueError, match="Duplicate native variant override"):
        plan_native_dnp_updates(revisions, [_component()], {"R1": entry})
    assert entry["block"] == snapshot


@pytest.mark.parametrize(
    ("override", "variant", "base_dnp", "expected"),
    [
        (DNP, "lite", False, (True, True)),
        (DNP, "LITE", False, (True, True)),
        (DNP.replace("yes", "no"), "lite", True, (False, True)),
        (DNP, "default", False, (False, False)),
    ],
)
def test_native_saved_population_read(tmp_path, override, variant, base_dnp, expected) -> None:
    from kicad_mcp.tools.native_variant_sync import read_native_dnp_status

    component = {**_component(), "dnp": base_dnp}
    revisions = _source(tmp_path, override)
    before = revisions[0].path.read_bytes()
    assert read_native_dnp_status(revisions, [component], "R1", variant) == expected
    assert revisions[0].path.read_bytes() == before


@pytest.mark.parametrize(
    "reason",
    [
        "unknown_variant",
        "missing_reference",
        "multiunit",
        "unsupported",
        "duplicate",
        "missing_identity",
        "reserved_default",
    ],
)
def test_native_population_read_fails_closed(tmp_path, reason) -> None:
    from kicad_mcp.tools.native_variant_sync import read_native_dnp_status

    component = {**_component(), "dnp": False}
    variant, reference, override, extra = "lite", "R1", DNP, ""
    if reason == "unknown_variant":
        variant = "unseen"
    elif reason == "missing_reference":
        reference = "R9"
    elif reason == "multiunit":
        component["native_instance"] = NativeSymbolInstance(PATH, "/child/", (SYMBOL, ROOT))
    elif reason == "unsupported":
        override = '(variant (name "lite") (field (name "Value") (value "2k")))'
    elif reason == "duplicate":
        extra = f'(path "{PATH}" (reference "R1"))'
    elif reason == "missing_identity":
        component.pop("native_instance")
    elif reason == "reserved_default":
        override = DNP.replace("lite", "default")
        variant = "default"
    with pytest.raises(ValueError, match="variant|Variant|reference|Reference"):
        read_native_dnp_status(
            _source(tmp_path, override, extra=extra), [component], reference, variant
        )


@pytest.mark.parametrize("baseline", [None, "yes", 1])
def test_native_read_refuses_unverified_baseline(tmp_path: Path, baseline: object) -> None:
    from kicad_mcp.tools.native_variant_sync import read_native_dnp_status

    with pytest.raises(ValueError, match="Missing verified native variant baseline"):
        read_native_dnp_status(_source(tmp_path), [{**_component(), "dnp": baseline}], "R1", "lite")


@pytest.mark.parametrize("scenario", ["stable", "metadata_changed", "sheet_changed"])
def test_native_status_uses_saved_evidence_and_rejects_changed_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    import json

    from kicad_mcp.tools import schematic_transfer, variants
    from kicad_mcp.tools.schematic import SchematicChangedDuringAnalysisError

    revisions = _source(tmp_path)
    original = revisions[0].content
    evidence = schematic_transfer._HierarchySyncEvidence(
        components=[{**_component(), "dnp": False}], nets={}, revisions=revisions
    )
    state = {"default_variant": "default", "variants": {"lite": {"overrides": {}}}}
    latest = {**state, "active_variant": "lite"} if scenario == "metadata_changed" else state
    snapshots = iter([state, latest])
    monkeypatch.setattr(variants, "_load_state", lambda: next(snapshots))

    def hierarchy():
        if scenario == "sheet_changed":
            revisions[0].path.write_bytes(original + b"\n")
        return evidence

    monkeypatch.setattr(schematic_transfer, "_hierarchy_sync_evidence", hierarchy)
    if scenario == "metadata_changed":
        with pytest.raises(ValueError, match="Variant metadata changed"):
            variants.variant_get_component_status("lite", "R1", native_kicad=True)
    elif scenario == "sheet_changed":
        with pytest.raises(SchematicChangedDuringAnalysisError, match="Schematic changed"):
            variants.variant_get_component_status("lite", "R1", native_kicad=True)
    else:
        status = json.loads(variants.variant_get_component_status("lite", "R1", native_kicad=True))
        assert status == {
            "reference": "R1",
            "variant": "lite",
            "dnp": True,
            "populated": False,
            "override_source": "native_schematic_instance",
            "status_scope": "saved_native_schematic_population",
            "native_kicad_effective": True,
            "pcb_population_verified": False,
        }
    assert revisions[0].path.read_bytes() == original + (
        b"\n" if scenario == "sheet_changed" else b""
    )


@pytest.mark.parametrize(
    "sheet_variant",
    [
        DNP,
        '(variant (name "lite") (in_bom no))',
        '(variant (name "lite") (field (name "Value") (value "2k")))',
    ],
)
def test_sheet_variant_is_never_reported_as_verified_component_population(
    tmp_path: Path, sheet_variant: str
) -> None:
    from kicad_mcp.tools.native_variant_sync import read_native_dnp_status

    revisions = _source(tmp_path)
    source = revisions[0].path
    content = source.read_text(encoding="utf-8")
    source.write_text(
        content[:-1]
        + f'(sheet (uuid "{SHEET}") (instances (project "main" '
        + f'(path "/{ROOT}" (page "2") {sheet_variant}))))'
        + ")",
        encoding="utf-8",
    )
    revisions = [SchematicFileRevision.capture(source)]
    original = source.read_bytes()
    component = {**_component(), "dnp": False}
    with pytest.raises(ValueError, match="sheet-instance variant"):
        read_native_dnp_status(revisions, [component], "R1", "lite")
    with pytest.raises(ValueError, match="sheet-instance variant"):
        plan_native_dnp_updates(revisions, [component], {"R1": _entry()})
    assert source.read_bytes() == original


def test_native_declared_variant_without_instance_override(tmp_path: Path) -> None:
    from kicad_mcp.tools.native_variant_sync import read_native_dnp_status

    revisions = _source(tmp_path, "")
    component = {**_component(), "dnp": False}
    assert read_native_dnp_status(
        revisions, [component], "R1", "Full", declared_names={"Full"}
    ) == (False, False)
    with pytest.raises(ValueError, match="Missing or ambiguous"):
        read_native_dnp_status(revisions, [component], "R1", "Unknown", declared_names={"Full"})


@pytest.mark.parametrize(
    "entries",
    [
        None,
        {},
        [{"name": "Full"}, {"name": "full"}],
        [{"name": "default"}],
        [{"name": "bad/name"}],
        [{"name": "Full", "description": 2}],
        [{"description": "missing name"}],
    ],
)
def test_native_project_registry_rejects_malformed_entries(entries: object) -> None:
    from kicad_mcp.tools.native_variant_sync import native_variant_names

    with pytest.raises(ValueError, match="native variant"):
        native_variant_names({"schematic": {"variants": entries}})


def test_native_project_registry_preserves_independent_metadata() -> None:
    from kicad_mcp.tools.native_variant_sync import native_variant_names

    payload = {
        "schematic": {"variants": [{"name": "Full", "description": "baseline", "future": 42}]},
        "variants": {"variants": {"custom": {}}},
    }
    assert native_variant_names(payload) == {"Full"}
    assert native_variant_names({"variants": payload["variants"]}) == set()


@pytest.mark.parametrize("changed", [False, True])
def test_native_registry_readback_checks_project_revision(tmp_path, monkeypatch, changed) -> None:
    import json
    from types import SimpleNamespace

    from kicad_mcp.tools import schematic_transfer, variants
    from kicad_mcp.tools.schematic import SchematicChangedDuringAnalysisError

    revisions = _source(tmp_path, "")
    project = tmp_path / "main.kicad_pro"
    project.write_text(
        json.dumps({"schematic": {"variants": [{"name": "NativeFull"}]}}), encoding="utf-8"
    )
    state = {"default_variant": "default", "variants": {"default": {"overrides": {}}}}
    monkeypatch.setattr(variants, "_load_state", lambda: state)
    monkeypatch.setattr(
        variants, "get_config", lambda: SimpleNamespace(project_dir=tmp_path, project_file=project)
    )

    def hierarchy():
        if changed:
            project.write_text("{}", encoding="utf-8")
        return schematic_transfer._HierarchySyncEvidence(
            components=[{**_component(), "dnp": False}], nets={}, revisions=revisions
        )

    monkeypatch.setattr(schematic_transfer, "_hierarchy_sync_evidence", hierarchy)
    if changed:
        with pytest.raises(SchematicChangedDuringAnalysisError):
            variants.variant_get_component_status("NativeFull", "R1", native_kicad=True)
    else:
        status = json.loads(
            variants.variant_get_component_status("NativeFull", "R1", native_kicad=True)
        )
        assert status["populated"] is True
        assert status["pcb_population_verified"] is False


def test_native_target_requires_unique_verified_instance(tmp_path) -> None:
    from kicad_mcp.tools.native_variant_sync import native_dnp_target

    revisions = _source(tmp_path)
    component = {**_component(), "dnp": False}
    assert native_dnp_target(revisions, [component], "R1") == revisions[0].path
    for components in ([], [component, component]):
        with pytest.raises(ValueError, match="Missing or ambiguous"):
            native_dnp_target(revisions, components, "R1")


@pytest.mark.parametrize("payload", [{"schematic": []}, {"schematic": {"variants": [42]}}])
def test_native_registry_rejects_invalid_structure(payload: dict) -> None:
    from kicad_mcp.tools.native_variant_sync import native_variant_names

    with pytest.raises(ValueError, match="native variant"):
        native_variant_names(payload)


@pytest.mark.parametrize(
    "scenario", ["redirect", "oversize", "changed_size", "non_object", "switch"]
)
def test_native_registry_rejects_unverified_project(tmp_path, monkeypatch, scenario) -> None:
    import json
    from types import SimpleNamespace

    from kicad_mcp.tools import schematic_transfer, variants

    revisions = _source(tmp_path, "")
    project = tmp_path / "main.kicad_pro"
    payload = {"schematic": {"variants": [{"name": "NativeFull"}]}}
    project.write_text(json.dumps(payload), encoding="utf-8")
    state = {"default_variant": "default", "variants": {"default": {"overrides": {}}}}
    cfg = SimpleNamespace(project_dir=tmp_path, project_file=project)
    monkeypatch.setattr(variants, "_load_state", lambda: state)
    monkeypatch.setattr(variants, "get_config", lambda: cfg)
    if scenario == "redirect":
        cfg.project_dir = None
        message = "Redirected"
    elif scenario == "oversize":
        with project.open("wb") as stream:
            stream.truncate(32 * 1024 * 1024 + 1)
        message = "size limit"
    elif scenario == "changed_size":
        captured = SchematicFileRevision.capture(project)
        monkeypatch.setattr(
            SchematicFileRevision,
            "capture",
            lambda _path: SchematicFileRevision(
                captured.path, captured.identity, b" " * (32 * 1024 * 1024 + 1)
            ),
        )
        message = "size limit"
    elif scenario == "non_object":
        project.write_text("[]", encoding="utf-8")
        message = "Malformed"
    else:
        message = "selection changed"

        def hierarchy():
            cfg.project_file = None
            return schematic_transfer._HierarchySyncEvidence(
                components=[{**_component(), "dnp": False}], nets={}, revisions=revisions
            )

        monkeypatch.setattr(schematic_transfer, "_hierarchy_sync_evidence", hierarchy)
    with pytest.raises(ValueError, match=message):
        variants.variant_get_component_status("NativeFull", "R1", native_kicad=True)


def test_native_target_rejects_duplicate_physical_uuid(tmp_path: Path) -> None:
    from kicad_mcp.tools.native_variant_sync import native_dnp_target

    revisions = _source(tmp_path)
    other = tmp_path / "other.kicad_sch"
    other.write_text(f'(kicad_sch (symbol (uuid "{SYMBOL}")))', encoding="utf-8")
    revisions.append(SchematicFileRevision.capture(other))
    with pytest.raises(ValueError, match="ambiguous native variant source file"):
        native_dnp_target(revisions, [_component()], "R1")
