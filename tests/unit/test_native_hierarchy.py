"""Native export import must preserve instance identity and connectivity."""

import json
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from kicad_mcp.ir.circuit_ir import IRCircuit
from kicad_mcp.ir.engineering_graph import EngineeringGraph, GraphEdgeKind, GraphEntityKind
from kicad_mcp.ir.engineering_graph_from_ir import graph_from_circuit, update_graph_from_circuit
from kicad_mcp.ir.native_netlist import parse_native_netlist
from kicad_mcp.project import incremental_state as state_module
from kicad_mcp.project.evidence_current_state import canonical_graph_entity_sha256
from kicad_mcp.project.incremental_state import (
    NativeHierarchySnapshot,
    PersistentProjectState,
    StateRebuildRequiredError,
    capture_native_hierarchy,
)

ROOT = "10000000-0000-0000-0000-100000000001"
A = "10000000-0000-0000-0000-100000000002"
B = "10000000-0000-0000-0000-100000000003"
SYMBOL = "10000000-0000-0000-0000-100000000004"
XML = f"""<export version="E">
<design><sheet name="/" tstamps="/">
<title_block><source>main.kicad_sch</source></title_block></sheet>
<sheet name="/A/" tstamps="/{A}/">
<title_block><source>child.kicad_sch</source></title_block></sheet>
<sheet name="/B/" tstamps="/{B}/">
<title_block><source>child.kicad_sch</source></title_block></sheet>
</design><components>
<comp ref="R1"><value>10k</value><libsource lib="Device" part="R"/>
<sheetpath names="/A/" tstamps="/{A}/"/><tstamps>{SYMBOL}</tstamps></comp>
<comp ref="R2"><value>10k</value><libsource lib="Device" part="R"/>
<sheetpath names="/B/" tstamps="/{B}/"/><tstamps>{SYMBOL}</tstamps></comp>
</components><nets><net name="GND" class="Default">
<node ref="R1" pin="1" pintype="passive"/><node ref="R2" pin="1" pintype="passive"/>
</net></nets></export>"""


def parse(xml: str = XML) -> IRCircuit:
    return parse_native_netlist(xml.encode(), root_uuid=ROOT, root_name="main.kicad_sch")


def test_repeated_sheet_instances_preserve_native_links_and_net_edges() -> None:
    circuit = parse()
    graph = graph_from_circuit(circuit)
    assert len(circuit.components) == 2
    assert circuit.sheet_hierarchy == (f"/{ROOT}", f"/{ROOT}/{A}", f"/{ROOT}/{B}")
    components = graph.entities_of_kind(GraphEntityKind.COMPONENT)
    assert [entity.stable_key for entity in components] == ["R1", "R2"]
    assert [entity.native_links[-1].key for entity in components] == [
        f"/{ROOT}/{A}/{SYMBOL}",
        f"/{ROOT}/{B}/{SYMBOL}",
    ]
    assert sum(edge.kind == GraphEdgeKind.CONNECTS_TO for edge in graph.edges) == 2
    assert graph.to_document() == graph_from_circuit(parse()).to_document()


def test_native_attribute_update_preserves_provenance() -> None:
    before = parse()
    after = parse(XML.replace("<value>10k</value>", "<value>12k</value>", 1))
    graph = graph_from_circuit(before)
    result = update_graph_from_circuit(graph, before, after)
    assert result.work_units == 1
    assert graph.to_document() == graph_from_circuit(after).to_document()
    after.native_instances["R1"] = replace(after.native_instances["R1"], symbol_uuids=(B,))
    with pytest.raises(ValueError, match="rebuild"):
        update_graph_from_circuit(graph, before, after)


@pytest.mark.parametrize(
    "old,new",
    [
        ('version="E"', 'version="F"'),
        ('ref="R2"', 'ref="R1"'),
        ('<node ref="R2" pin="1"', '<node ref="absent" pin="1"'),
        ('<node ref="R2" pin="1"', '<node ref="R1" pin="1"'),
        (f'<sheetpath names="/B/" tstamps="/{B}/"/>', f'<sheetpath names="/A/" tstamps="/{A}/"/>'),
        (
            f'<sheetpath names="/B/" tstamps="/{B}/"/>',
            '<sheetpath names="/B/" tstamps="/invalid/"/>',
        ),
    ],
)
def test_native_export_rejects_unknown_or_conflicting_identity(old: str, new: str) -> None:
    xml = XML.replace(old, new, 1)
    with pytest.raises(ValueError):
        parse(xml)


def test_native_export_rejects_xml_entities() -> None:
    with pytest.raises(ValueError):
        parse('<!DOCTYPE export [<!ENTITY a SYSTEM "file:///not-read">]>' + XML)


SOURCES = ("main.kicad_sch", "child.kicad_sch")
COMPAT = "kicad-10:xml-E:graph-v1"


@pytest.fixture
def native_project(tmp_path: Path) -> Path:
    sheets = "".join(
        f'(sheet (at 20 30) (size 20 20) (uuid "{uid}") '
        f'(property "Sheetname" "{name}") (property "Sheetfile" "child.kicad_sch"))'
        for uid, name in ((A, "A"), (B, "B"))
    )
    (tmp_path / SOURCES[0]).write_text(
        f'(kicad_sch (version 20250114) (uuid "{ROOT}") {sheets})', encoding="utf-8"
    )
    (tmp_path / SOURCES[1]).write_text(
        f'(kicad_sch (version 20250114) (uuid "{B}") '
        f'(symbol (lib_id "Device:R") (uuid "{SYMBOL}") (property "Value" "10k")))',
        encoding="utf-8",
    )
    return tmp_path


def _capture(root: Path, xml: str = XML) -> NativeHierarchySnapshot:
    def cli(*args: str) -> tuple[int, str, str]:
        copied = Path(args[-1])
        assert copied.parent != root
        assert copied.name == SOURCES[0]
        assert copied.read_bytes() == (root / SOURCES[0]).read_bytes()
        Path(args[-2]).write_text(xml, encoding="utf-8")
        return 0, "", ""

    return capture_native_hierarchy(root, SOURCES[0], SOURCES, run_cli=cli)


def _reopen(root: Path, snapshot: NativeHierarchySnapshot) -> PersistentProjectState:
    return PersistentProjectState.load_verified(
        root,
        root / ".kicad-mcp-cache" / "native.json",
        project_key=ROOT,
        native_sources=SOURCES,
        compatibility_key=COMPAT,
        native_snapshot=snapshot,
    )


def test_native_state_reopen_and_bounded_attribute_edit(native_project: Path) -> None:
    root = native_project
    before = _capture(root)
    state = PersistentProjectState.rebuild_native(before, compatibility_key=COMPAT)
    cache = root / ".kicad-mcp-cache" / "native.json"
    state.save_atomic(cache)
    assert _reopen(root, before).graph.to_document() == state.graph.to_document()
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            root, cache, project_key=ROOT, native_sources=SOURCES, compatibility_key=COMPAT
        )
    token = state.prepare_native_edit()
    child = root / SOURCES[1]
    child.write_text(child.read_text().replace("10k", "12k"), encoding="utf-8")
    with pytest.raises(StateRebuildRequiredError):
        state.verify_sources()
    # A reused sheet's value change applies to both instances.
    after = _capture(root, XML.replace("10k", "12k"))
    entry = state.apply_hierarchy_edit(token, before, after)
    assert entry.work_units == 2
    assert state.graph.to_document() == graph_from_circuit(after.circuit).to_document()
    state.save_atomic(cache)
    assert _reopen(root, after).graph.to_document() == state.graph.to_document()
    with pytest.raises(StateRebuildRequiredError):
        _reopen(root, before)
    (root / "new.kicad_sch").write_text("(kicad_sch)", encoding="utf-8")
    with pytest.raises(StateRebuildRequiredError):
        state.verify_sources()


def test_native_topology_change_requires_clean_rebuild(native_project: Path) -> None:
    before = _capture(native_project)
    state = PersistentProjectState.rebuild_native(before, compatibility_key=COMPAT)
    token = state.prepare_native_edit()
    child = native_project / SOURCES[1]
    child.write_text(child.read_text() + "\n", encoding="utf-8")
    after = _capture(native_project, XML.replace('name="GND"', 'name="SIGNAL"'))
    original = state.graph.to_document()
    with pytest.raises(StateRebuildRequiredError, match="rebuild"):
        state.apply_hierarchy_edit(token, before, after)
    assert state.graph.to_document() == original
    rebuilt = PersistentProjectState.rebuild_native(after, compatibility_key=COMPAT)
    assert rebuilt.graph.to_document() == graph_from_circuit(after.circuit).to_document()


@pytest.mark.parametrize(
    "filename", ["../child.kicad_sch", "/child.kicad_sch", "missing.kicad_sch"]
)
def test_capture_rejects_untracked_or_escaped_sheet_before_export(
    native_project: Path,
    filename: str,
) -> None:
    root = native_project / SOURCES[0]
    root.write_text(root.read_text().replace("child.kicad_sch", filename), encoding="utf-8")

    def unexpected_cli(*_args: str) -> tuple[int, str, str]:
        pytest.fail("unsafe source must not reach the native CLI")

    with pytest.raises(ValueError):
        capture_native_hierarchy(native_project, SOURCES[0], SOURCES, run_cli=unexpected_cli)


def test_capture_rejects_unverified_symbol_stamp(native_project: Path) -> None:
    xml = XML.replace(SYMBOL, ROOT)
    with pytest.raises(ValueError, match="not on its declared source sheet"):
        _capture(native_project, xml)


@pytest.mark.parametrize("version", ["20231120", "20260101", "20260306"])
def test_capture_accepts_formats_saved_since_kicad_8(native_project: Path, version: str) -> None:
    for name in SOURCES:
        source = native_project / name
        source.write_text(source.read_text().replace("20250114", version), encoding="utf-8")
    _capture(native_project)


@pytest.mark.parametrize("version", ["20230121", "20260307", "20990101", "202501140"])
def test_capture_rejects_unknown_source_version(native_project: Path, version: str) -> None:
    child = native_project / SOURCES[1]
    child.write_text(child.read_text().replace("20250114", version), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported native schematic version"):
        _capture(native_project)


def test_capture_rejects_missing_native_sheet_instance(native_project: Path) -> None:
    xml = XML.replace(
        f'<sheet name="/B/" tstamps="/{B}/">\n'
        "<title_block><source>child.kicad_sch</source></title_block></sheet>",
        "",
    )
    with pytest.raises(ValueError, match="does not cover"):
        _capture(native_project, xml)


def test_native_state_rejects_self_consistent_forged_cache(native_project: Path) -> None:
    snapshot = _capture(native_project)
    state = PersistentProjectState.rebuild_native(snapshot, compatibility_key=COMPAT)
    path = native_project / ".kicad-mcp-cache" / "native.json"
    state.save_atomic(path)
    component = state.graph.entities_of_kind(GraphEntityKind.COMPONENT)[0]
    # Even recomputing cached entity hashes cannot make a false native link authoritative.
    forged = replace(component, native_links=component.native_links[:-1])
    state.graph.entities[component.entity_id] = forged
    state.entity_hashes[component.entity_id] = canonical_graph_entity_sha256(forged)
    state.save_atomic(path)
    with pytest.raises(StateRebuildRequiredError):
        _reopen(native_project, snapshot)


def test_capture_rejects_concurrent_source_change(native_project: Path) -> None:
    def cli(*args: str) -> tuple[int, str, str]:
        Path(args[-2]).write_text(XML, encoding="utf-8")
        child = native_project / SOURCES[1]
        child.write_text(child.read_text() + "\n", encoding="utf-8")
        return 0, "", ""

    with pytest.raises(StateRebuildRequiredError, match="source changed during native export"):
        capture_native_hierarchy(native_project, SOURCES[0], SOURCES, run_cli=cli)


def test_capture_rejects_symlinked_sheet(native_project: Path) -> None:
    child = native_project / SOURCES[1]
    outside = native_project.parent / "external.kicad_sch"
    outside.write_bytes(child.read_bytes())
    child.unlink()
    try:
        child.symlink_to(outside)
    except OSError:
        pytest.skip("symlink unavailable on this host")
    with pytest.raises(StateRebuildRequiredError, match="symlinked"):
        _capture(native_project)


def test_capture_rejects_cycle(native_project: Path) -> None:
    root = native_project / SOURCES[0]
    root.write_text(root.read_text().replace("child.kicad_sch", "main.kicad_sch"), encoding="utf-8")
    with pytest.raises(ValueError, match="cyclic"):
        _capture(native_project)


def test_hierarchy_reopen_rejects_previous_session_edit_token(native_project: Path) -> None:
    before = _capture(native_project)
    original = PersistentProjectState.rebuild_native(before, compatibility_key=COMPAT)
    stale = original.prepare_native_edit()
    original.save_atomic(native_project / ".kicad-mcp-cache" / "native.json")
    current = _reopen(native_project, before)
    token = current.prepare_native_edit()
    child = native_project / SOURCES[1]
    child.write_text(child.read_text().replace("10k", "12k"), encoding="utf-8")
    after = _capture(native_project, XML.replace("10k", "12k"))
    unchanged = current.to_document()
    with pytest.raises(StateRebuildRequiredError, match="stale"):
        current.apply_hierarchy_edit(stale, before, after)
    assert current.to_document() == unchanged
    assert current.apply_hierarchy_edit(token, before, after).work_units == 2


def test_native_reopen_does_not_deserialize_cached_graph(
    native_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = _capture(native_project)
    state = PersistentProjectState.rebuild_native(snapshot, compatibility_key=COMPAT)
    state.save_atomic(native_project / ".kicad-mcp-cache" / "native.json")

    def unexpected_deserialization(*_args: object) -> EngineeringGraph:
        pytest.fail("native reopen must reuse its freshly constructed authoritative graph")

    monkeypatch.setattr(EngineeringGraph, "from_document", unexpected_deserialization)
    loaded = _reopen(native_project, snapshot)
    assert loaded.to_document() == state.to_document()


@pytest.mark.parametrize(
    "tamper", ["duplicate_edge", "duplicate_entity", "numeric_bool", "extra_field"]
)
def test_native_reopen_rejects_noncanonical_cached_graph(native_project: Path, tamper: str) -> None:
    snapshot = _capture(native_project)
    state = PersistentProjectState.rebuild_native(snapshot, compatibility_key=COMPAT)
    path = native_project / ".kicad-mcp-cache" / "native.json"
    state.save_atomic(path)
    document = json.loads(path.read_text(encoding="utf-8"))
    graph = document["graph"]
    if tamper == "duplicate_edge":
        graph["edges"].append(graph["edges"][0])
    elif tamper == "duplicate_entity":
        graph["entities"].append(graph["entities"][0])
    elif tamper == "numeric_bool":
        component = next(item for item in graph["entities"] if item["kind"] == "component")
        component["attributes"]["dnp"] = 0
    else:
        graph["unexpected"] = True
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(StateRebuildRequiredError):
        _reopen(native_project, snapshot)


def test_reopen_rechecks_native_sources_after_metadata_validation(
    native_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = _capture(native_project)
    state = PersistentProjectState.rebuild_native(snapshot, compatibility_key=COMPAT)
    state.save_atomic(native_project / ".kicad-mcp-cache" / "native.json")
    validate = state_module._validate_derived_dependencies

    def external_edit(derived: Mapping[str, object], entities: Mapping[str, str]) -> None:
        validate(derived, entities)
        child = native_project / SOURCES[1]
        child.write_text(child.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    monkeypatch.setattr(state_module, "_validate_derived_dependencies", external_edit)
    with pytest.raises(StateRebuildRequiredError):
        _reopen(native_project, snapshot)


def test_save_rejects_native_change_during_serialization(
    native_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = _capture(native_project)
    state = PersistentProjectState.rebuild_native(snapshot, compatibility_key=COMPAT)
    path = native_project / ".kicad-mcp-cache" / "native.json"
    state.save_atomic(path)
    original = path.read_bytes()
    serialize = state_module.PersistentProjectState.to_document
    state.stamp_derived("analysis", (next(iter(state.entity_hashes)),))

    def external_edit(current: PersistentProjectState) -> dict[str, object]:
        document = serialize(current)
        child = native_project / SOURCES[1]
        child.write_text(child.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        return document

    monkeypatch.setattr(PersistentProjectState, "to_document", external_edit)
    with pytest.raises(StateRebuildRequiredError):
        state.save_atomic(path)
    assert path.read_bytes() == original
    assert not list(path.parent.glob(".incremental-*"))


@pytest.mark.parametrize("failure", ["fsync", "replace"])
def test_interrupted_sidecar_save_preserves_previous_state(
    native_project: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    snapshot = _capture(native_project)
    state = PersistentProjectState.rebuild_native(snapshot, compatibility_key=COMPAT)
    path = native_project / ".kicad-mcp-cache" / "native.json"
    state.save_atomic(path)
    original = path.read_bytes()
    state.stamp_derived("analysis", (next(iter(state.entity_hashes)),))

    def interrupted(*_args: object) -> None:
        raise OSError("simulated interrupted sidecar save")

    with monkeypatch.context() as patch:
        patch.setattr(state_module.os, failure, interrupted)
        with pytest.raises(OSError, match="interrupted sidecar"):
            state.save_atomic(path)
    assert path.read_bytes() == original
    assert not list(path.parent.glob(".incremental-*"))
    assert not _reopen(native_project, snapshot).derived_dependencies
    # A process terminated before rename can leave an incomplete temporary file.
    orphan = path.parent / ".incremental-interrupted"
    orphan.write_text('{"partial":', encoding="utf-8")
    assert not _reopen(native_project, snapshot).derived_dependencies
    state.save_atomic(path)
    assert _reopen(native_project, snapshot).derived_is_current("analysis")
    assert orphan.read_text(encoding="utf-8") == '{"partial":'


def test_independent_reader_sees_complete_sidecar_during_publish(
    native_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = _capture(native_project)
    state = PersistentProjectState.rebuild_native(snapshot, compatibility_key=COMPAT)
    path = native_project / ".kicad-mcp-cache" / "native.json"
    state.save_atomic(path)
    state.stamp_derived("analysis", (next(iter(state.entity_hashes)),))
    publish = state_module.os.replace
    with ThreadPoolExecutor(max_workers=1) as reader:

        def read_before_publish(source: str, target: Path) -> None:
            old = reader.submit(_reopen, native_project, snapshot).result(timeout=5)
            assert not old.derived_dependencies
            publish(source, target)

        monkeypatch.setattr(state_module.os, "replace", read_before_publish)
        state.save_atomic(path)
    assert _reopen(native_project, snapshot).derived_is_current("analysis")
