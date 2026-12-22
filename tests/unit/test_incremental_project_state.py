"""#944 deterministic sidecar state with bounded, fail-closed graph updates."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from kicad_mcp.ir import IRCircuit, IRComponent, IRPin
from kicad_mcp.ir.engineering_graph import GraphEntityKind, canonical_entity_id
from kicad_mcp.ir.engineering_graph_from_ir import graph_from_circuit
from kicad_mcp.project.incremental_state import (
    MAX_CHANGE_JOURNAL,
    NativeHierarchySnapshot,
    PersistentProjectState,
    StateRebuildRequiredError,
    source_digests,
)

PROJECT_KEY = "10000000-0000-0000-0000-100000000001"
SOURCES = ("main.kicad_sch", "main.kicad_pcb")
COMPATIBILITY_KEY = "kicad-10.0.6:parser-v1:engineering-graph-v1"


def test_native_source_allowlist_preserved() -> None:
    from kicad_mcp.project.incremental_state import SUPPORTED_SOURCES

    assert SUPPORTED_SOURCES == frozenset({".kicad_sch", ".kicad_pcb", ".kicad_pro", ".kicad_dru"})


def _circuit() -> IRCircuit:
    circuit = IRCircuit(
        source_path="main.kicad_sch",
        source_uuid=PROJECT_KEY,
        title="bounded incremental fixture",
    )
    for ref in ("R1", "R2"):
        circuit.components[ref] = IRComponent(
            ref,
            "Device:R",
            "10k",
            "Resistor_SMD:R_0603_1608Metric",
            pins=(IRPin("1", "1"), IRPin("2", "2")),
        )
    return circuit


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "main.kicad_sch").write_bytes(b"(kicad_sch (version 20250114))")
    (tmp_path / "main.kicad_pcb").write_bytes(b"(kicad_pcb (version 20241229))")
    return tmp_path


def _state(root: Path) -> PersistentProjectState:
    return PersistentProjectState.rebuild(
        root, SOURCES, _circuit(), compatibility_key=COMPATIBILITY_KEY
    )


def test_deterministic_persistent_reopen_and_project_switch(project: Path) -> None:
    state = _state(project)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    original = path.read_bytes()
    state.save_atomic(path)
    assert path.read_bytes() == original
    loaded = PersistentProjectState.load_verified(
        project,
        path,
        project_key=PROJECT_KEY,
        native_sources=SOURCES,
        compatibility_key=COMPATIBILITY_KEY,
    )
    assert loaded.graph.to_document() == state.graph.to_document()
    assert loaded.entity_hashes == state.entity_hashes
    assert loaded.generation == 0
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key="other-project",
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


def test_bounded_edit_preserves_unrelated_entities_and_invalidates_derived(project: Path) -> None:
    state = _state(project)
    before = _circuit()
    token = state.prepare_native_edit()
    changed = canonical_entity_id(PROJECT_KEY, GraphEntityKind.COMPONENT, "R1")
    stable = canonical_entity_id(PROJECT_KEY, GraphEntityKind.COMPONENT, "R2")
    preserved = state.graph.entities[stable]
    preserved_digest = state.entity_hashes[stable]
    state.stamp_derived("r1-analysis", (changed,))
    state.stamp_derived("r2-analysis", (stable,))
    updated = _circuit()
    updated.components["R1"] = replace(updated.components["R1"], value="12k")
    (project / "main.kicad_sch").write_bytes(b"(kicad_sch (version 20250114) (R1 12k))")
    entry = state.apply_native_edit(
        token, before, updated, expected_new_hashes=source_digests(project, SOURCES)
    )
    assert entry.work_units == 1
    assert entry.updated_entities == (changed,)
    assert state.entity_hashes[stable] == preserved_digest
    assert state.graph.entities[stable] is preserved
    assert not state.derived_is_current("r1-analysis")
    assert state.derived_is_current("r2-analysis")
    assert state.graph.to_document() == graph_from_circuit(updated).to_document()
    assert state.generation == 1
    assert len(state.journal) == 1
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    reopened = PersistentProjectState.load_verified(
        project,
        path,
        project_key=PROJECT_KEY,
        native_sources=SOURCES,
        compatibility_key=COMPATIBILITY_KEY,
    )
    assert reopened.graph.to_document() == state.graph.to_document()
    assert not reopened.derived_is_current("r1-analysis")
    assert reopened.derived_is_current("r2-analysis")


def test_unknown_external_edit_forces_rebuild(project: Path) -> None:
    state = _state(project)
    state.stamp_derived("any", (canonical_entity_id(PROJECT_KEY, GraphEntityKind.COMPONENT, "R2"),))
    state.save_atomic(project / ".kicad-mcp-cache" / "graph.json")
    (project / "main.kicad_pcb").write_bytes(b"(kicad_pcb (modified externally))")
    with pytest.raises(StateRebuildRequiredError, match="unrecognized"):
        state.prepare_native_edit()
    assert not state.derived_is_current("any")
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            project,
            project / ".kicad-mcp-cache" / "graph.json",
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


def test_mismatched_readback_cannot_mutate_graph(project: Path) -> None:
    state = _state(project)
    old_graph = state.graph.to_document()
    token = state.prepare_native_edit()
    edited = _circuit()
    edited.components["R1"] = replace(edited.components["R1"], value="12k")
    (project / "main.kicad_sch").write_text("new bytes")
    before = _circuit()
    with pytest.raises(StateRebuildRequiredError, match="read-back"):
        state.apply_native_edit(token, before, edited, expected_new_hashes={})
    assert state.graph.to_document() == old_graph
    assert state.generation == 0
    stale_token = replace(token, generation=1)
    expected_hashes = source_digests(project, SOURCES)
    with pytest.raises(StateRebuildRequiredError, match="stale"):
        state.apply_native_edit(
            stale_token,
            before,
            edited,
            expected_new_hashes=expected_hashes,
        )


def test_structural_edit_requires_clean_graph_rebuild(project: Path) -> None:
    state = _state(project)
    token = state.prepare_native_edit()
    changed = _circuit()
    changed.components.pop("R2")
    (project / "main.kicad_sch").write_text("removed R2")
    old = state.graph.to_document()
    before = _circuit()
    expected_hashes = source_digests(project, SOURCES)
    with pytest.raises(StateRebuildRequiredError, match="identity set changed"):
        state.apply_native_edit(
            token,
            before,
            changed,
            expected_new_hashes=expected_hashes,
        )
    assert state.graph.to_document() == old


def test_no_semantic_update_cannot_claim_native_refresh(project: Path) -> None:
    state = _state(project)
    token = state.prepare_native_edit()
    (project / "main.kicad_pcb").write_text("pcb-only edit")
    before = _circuit()
    after = _circuit()
    expected_hashes = source_digests(project, SOURCES)
    with pytest.raises(StateRebuildRequiredError, match="without bounded graph update"):
        state.apply_native_edit(
            token,
            before,
            after,
            expected_new_hashes=expected_hashes,
        )


@pytest.mark.parametrize("field", ["schema_version", "graph_schema_version", "project_key"])
def test_schema_or_identity_change_invalidates_snapshot(project: Path, field: str) -> None:
    state = _state(project)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    contents = json.loads(path.read_text())
    contents[field] = 999
    path.write_text(json.dumps(contents))
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


def test_corrupted_graph_digests_do_not_survive_reopen(project: Path) -> None:
    state = _state(project)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    contents = json.loads(path.read_text())
    key = next(iter(contents["entity_hashes"]))
    contents["entity_hashes"][key] = "0" * 64
    path.write_text(json.dumps(contents))
    with pytest.raises(StateRebuildRequiredError, match="snapshot cannot"):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


def test_cache_and_source_symlinks_fail_closed(project: Path, tmp_path: Path) -> None:
    outsider = tmp_path.parent / f"outside-{tmp_path.name}.json"
    outsider.write_text("sentinel")
    path = project / ".kicad-mcp-cache" / "graph.json"
    path.parent.mkdir()
    path.symlink_to(outsider)
    state = _state(project)
    with pytest.raises(StateRebuildRequiredError, match="symlink"):
        state.save_atomic(path)
    assert outsider.read_text() == "sentinel"
    path.unlink()
    (project / "main.kicad_sch").unlink()
    (project / "main.kicad_sch").symlink_to(outsider)
    with pytest.raises(StateRebuildRequiredError):
        _state(project)
    outsider.unlink()


def test_tracked_path_scope_cannot_escape_project(project: Path) -> None:
    with pytest.raises(StateRebuildRequiredError):
        source_digests(project, ("../outside.kicad_sch",))
    state = _state(project)
    escaped = project.parent / "leaked.json"
    with pytest.raises(StateRebuildRequiredError):
        state.save_atomic(escaped)


def test_missing_cache_file_requires_clean_rebuild(project: Path) -> None:
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            project,
            project / ".kicad-mcp-cache" / "not-created.json",
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


def test_journal_is_bounded_after_repeated_native_edits(project: Path) -> None:
    state = _state(project)
    previous = _circuit()
    for generation in range(MAX_CHANGE_JOURNAL + 3):
        token = state.prepare_native_edit()
        current = _circuit()
        current.components["R1"] = replace(current.components["R1"], value=str(generation))
        # Before must reflect the last committed state, not a fabricated snapshot.
        if generation:
            previous.components["R1"] = replace(
                previous.components["R1"], value=str(generation - 1)
            )
        (project / "main.kicad_sch").write_text(f"native edit {generation}")
        state.apply_native_edit(
            token,
            previous,
            current,
            expected_new_hashes=source_digests(project, SOURCES),
        )
        previous = current
    assert state.generation == MAX_CHANGE_JOURNAL + 3
    assert len(state.journal) == MAX_CHANGE_JOURNAL
    assert state.journal[0].generation == 4
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    reopened = PersistentProjectState.load_verified(
        project,
        path,
        project_key=PROJECT_KEY,
        native_sources=SOURCES,
        compatibility_key=COMPATIBILITY_KEY,
    )
    assert reopened.journal == state.journal


def test_new_hierarchical_sheet_invalidates_tracked_inventory(project: Path) -> None:
    state = _state(project)
    (project / "power.kicad_sch").write_text("(kicad_sch (power))")
    with pytest.raises(StateRebuildRequiredError, match="inventory changed"):
        state.prepare_native_edit()


def test_removed_or_relinked_source_invalidates_state(project: Path) -> None:
    state = _state(project)
    (project / "main.kicad_pcb").rename(project / "board.kicad_pcb")
    with pytest.raises(StateRebuildRequiredError, match="inventory changed"):
        state.prepare_native_edit()


@pytest.mark.parametrize("tamper", ["journal_gap", "journal_scope", "graph_schema"])
def test_invalid_persisted_metadata_never_reused(project: Path, tamper: str) -> None:
    state = _state(project)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    document = json.loads(path.read_text())
    if tamper == "journal_gap":
        document["journal"] = [
            {
                "generation": 10,
                "changed_sources": ["main.kicad_sch"],
                "updated_entities": ["test-id"],
                "invalidated_entities": ["test-id"],
                "work_units": 1,
            }
        ]
        document["generation"] = 10
    elif tamper == "journal_scope":
        document["journal"] = [
            {
                "generation": 1,
                "changed_sources": ["untracked.kicad_sch"],
                "updated_entities": ["test-id"],
                "invalidated_entities": ["test-id"],
                "work_units": 1,
            }
        ]
        document["generation"] = 1
    else:
        document["graph"]["schema_version"] = "1-draft"
    path.write_text(json.dumps(document))
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


def test_rejected_untrusted_digest_cannot_poison_state(project: Path) -> None:
    state = _state(project)
    token = state.prepare_native_edit()
    edited = _circuit()
    edited.components["R1"] = replace(edited.components["R1"], value="4k7")
    (project / "main.kicad_sch").write_text("trusted native content")
    hashes = source_digests(project, SOURCES)
    hashes["main.kicad_sch"] = "f" * 64
    before = _circuit()
    with pytest.raises(StateRebuildRequiredError, match="read-back"):
        state.apply_native_edit(token, before, edited, expected_new_hashes=hashes)
    assert state.generation == 0


def test_large_synthetic_graph_bounded_update_and_full_rebuild_match(project: Path) -> None:
    """Graph-only 1,024-component fixture, NOT a KiCad-native benchmark board."""
    before = _circuit()
    before.sheet_hierarchy = ("top",)  # synthetic scale only; not native hierarchy evidence
    for number in range(3, 1025):
        ref = f"R{number}"
        before.components[ref] = IRComponent(ref, "Device:R", "10k", "Resistor_SMD:R_0603")
    state = PersistentProjectState.rebuild(
        project, SOURCES, before, compatibility_key=COMPATIBILITY_KEY
    )
    baseline_entities = len(state.graph.entities)
    unchanged = canonical_entity_id(PROJECT_KEY, GraphEntityKind.COMPONENT, "R1024")
    identity = state.graph.entities[unchanged]
    token = state.prepare_native_edit()
    after = _circuit()
    after.sheet_hierarchy = before.sheet_hierarchy
    after.components.update(before.components)
    after.components["R2"] = replace(after.components["R2"], value="22k")
    (project / "main.kicad_sch").write_text("native readback placeholder for IR-only unit test")
    entry = state.apply_native_edit(
        token, before, after, expected_new_hashes=source_digests(project, SOURCES)
    )
    assert len(state.graph.entities) == baseline_entities
    assert entry.work_units == 1
    assert state.graph.entities[unchanged] is identity
    assert state.graph.to_document() == graph_from_circuit(after).to_document()


@pytest.mark.parametrize(
    ("fixture_name", "should_reject"),
    [
        ("pass_minimal_mcu_board", False),
        ("fail_sismosmart_like_hierarchy", True),
    ],
)
def test_existing_native_schematic_fixtures_observe_sheet_boundary(
    fixture_name: str, should_reject: bool
) -> None:
    """Maintained real KiCad files preserve the one-sheet acceptance boundary."""
    from kicad_mcp.project.incremental_state import SUPPORTED_SOURCES

    root = Path(__file__).resolve().parents[1] / "fixtures" / "benchmark_projects" / fixture_name
    sources = tuple(
        sorted(
            p.relative_to(root).as_posix() for p in root.rglob("*") if p.suffix in SUPPORTED_SOURCES
        )
    )
    if should_reject:
        with pytest.raises(StateRebuildRequiredError, match="hierarch"):
            source_digests(root, sources)
    else:
        assert source_digests(root, sources)


def test_native_hierarchical_ir_cannot_be_persisted_as_complete_graph(project: Path) -> None:
    """Root-only semantic IR is not authoritative for a multi-sheet native design."""
    circuit = _circuit()
    circuit.sheet_hierarchy = ("main.kicad_sch", "power.kicad_sch")
    with pytest.raises(StateRebuildRequiredError, match="hierarch"):
        PersistentProjectState.rebuild(
            project, SOURCES, circuit, compatibility_key=COMPATIBILITY_KEY
        )


def test_root_sheet_reference_rejects_root_only_cache(project: Path) -> None:
    """One tracked schematic can still contain missing hierarchical instances."""
    (project / "main.kicad_sch").write_text(
        '(kicad_sch (version 20250114) (sheet (property "Sheetname" "power") '
        '(property "Sheetfile" "power.kicad_sch")))'
    )
    circuit = _circuit()
    with pytest.raises(StateRebuildRequiredError, match="hierarch"):
        PersistentProjectState.rebuild(
            project, SOURCES, circuit, compatibility_key=COMPATIBILITY_KEY
        )


def test_root_sheet_token_across_stream_boundary_rejected(project: Path) -> None:
    """A sheet token straddling fixed-size reads must not evade discovery."""
    prefix = b'(kicad_sch (text "'
    suffix = b'") '
    padding = b"x" * (65534 - len(prefix) - len(suffix))
    (project / "main.kicad_sch").write_bytes(
        prefix + padding + suffix + b'(sheet (property "Sheetfile" "child.kicad_sch")))'
    )
    with pytest.raises(StateRebuildRequiredError, match="hierarch"):
        _state(project)


def test_nested_and_quoted_sheet_tokens_are_not_root_children(project: Path) -> None:
    """Reject native sheet nodes, not literal user text or nested symbol content."""
    (project / "main.kicad_sch").write_text(
        "(kicad_sch (version 20250114) "
        '(text "comment with (sheet (filename misleading.kicad_sch))") '
        '(lib_symbols (symbol "Device:R" (sheet (dummy 1)))))'
    )
    state = _state(project)
    assert state.source_hashes["main.kicad_sch"]


def test_escaped_literal_and_whitespace_do_not_create_sheet(project: Path) -> None:
    """Strings with escaped quotes and whitespace before a harmless node are safe."""
    (project / "main.kicad_sch").write_bytes(
        rb"(kicad_sch ("
        + b"\n   "
        + rb'text "a \"(sheet\" literal") '
        + rb'(sheet_instances (path "/")))'
    )
    assert _state(project).source_hashes["main.kicad_sch"]


@pytest.mark.parametrize(
    "invalid_root",
    [
        b"(kicad_sch (version 20250114)))",
        b"(kicad_sch (version 20250114)",
        b'(kicad_sch (text "never closed))',
    ],
)
def test_invalid_schematic_structure_cannot_be_cached(project: Path, invalid_root: bytes) -> None:
    (project / "main.kicad_sch").write_bytes(invalid_root)
    with pytest.raises(StateRebuildRequiredError, match="invalid native schematic structure"):
        _state(project)


def test_old_sidecar_with_unlisted_root_sheet_rejected(project: Path) -> None:
    """Changing root bytes plus forged source hash cannot legitimize partial IR."""
    import hashlib

    state = _state(project)
    cache_path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(cache_path)
    new_root = b'(kicad_sch (version 20250114) (sheet (property "Sheetfile" "missing.kicad_sch")))'
    (project / "main.kicad_sch").write_bytes(new_root)
    sidecar = json.loads(cache_path.read_text())
    sidecar["source_hashes"]["main.kicad_sch"] = hashlib.sha256(new_root).hexdigest()
    cache_path.write_text(json.dumps(sidecar))
    with pytest.raises(StateRebuildRequiredError, match="snapshot cannot"):
        PersistentProjectState.load_verified(
            project,
            cache_path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


def test_multiple_native_schematics_need_proven_hierarchy_parity(project: Path) -> None:
    (project / "power.kicad_sch").write_text("(kicad_sch (power))")
    sources = (*SOURCES, "power.kicad_sch")
    circuit = _circuit()
    with pytest.raises(StateRebuildRequiredError, match="hierarch"):
        PersistentProjectState.rebuild(
            project, sources, circuit, compatibility_key=COMPATIBILITY_KEY
        )


def test_prior_hierarchical_sidecar_cannot_be_reused(project: Path) -> None:
    """Existing snapshots must not sidestep tightened scope on load."""
    from kicad_mcp.project.evidence_current_state import canonical_graph_entity_sha256

    state = _state(project)
    project_entity = state.graph.entities_of_kind(GraphEntityKind.PROJECT)[0]
    project_entity.attributes["sheet_hierarchy"] = [
        "main.kicad_sch",
        "power.kicad_sch",
    ]
    state.entity_hashes[project_entity.entity_id] = canonical_graph_entity_sha256(project_entity)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    with pytest.raises(StateRebuildRequiredError, match="snapshot cannot"):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


def test_missing_project_entity_in_sidecar_requires_rebuild(project: Path) -> None:
    """Do not accept old or corrupted graph snapshots without project identity."""
    state = _state(project)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    contents = json.loads(path.read_text())
    project_id = canonical_entity_id(PROJECT_KEY, GraphEntityKind.PROJECT, "project")
    graph = contents["graph"]
    graph["entities"] = [
        entity for entity in graph["entities"] if entity["entity_id"] != project_id
    ]
    graph["edges"] = [
        edge
        for edge in graph["edges"]
        if edge["source_id"] != project_id and edge["target_id"] != project_id
    ]
    contents["entity_hashes"].pop(project_id)
    path.write_text(json.dumps(contents))
    with pytest.raises(StateRebuildRequiredError, match="snapshot cannot"):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


def test_kicad_parser_version_change_forces_rebuild(project: Path) -> None:
    state = _state(project)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key="kicad-11.0.0:parser-v2:engineering-graph-v1",
        )


def test_relocated_project_does_not_inherit_prior_analysis_state(
    project: Path, tmp_path: Path
) -> None:
    import shutil

    state = _state(project)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    relocated = tmp_path / "different-project-root"
    shutil.copytree(project, relocated)
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            relocated,
            relocated / ".kicad-mcp-cache" / "graph.json",
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


@pytest.mark.parametrize(
    "invalid_name",
    ["", "../other.kicad_sch", "folder\\escape.kicad_sch", "data.txt", "/outside/other.kicad_sch"],
)
def test_invalid_native_source_names_are_rejected(project: Path, invalid_name: str) -> None:
    with pytest.raises(StateRebuildRequiredError):
        source_digests(project, (invalid_name,))


def test_untrusted_inventory_duplicates_and_empty_names_rejected(project: Path) -> None:
    with pytest.raises(StateRebuildRequiredError, match="source list"):
        source_digests(project, (SOURCES[0], SOURCES[0]))
    with pytest.raises(StateRebuildRequiredError, match="at least one"):
        source_digests(project, ())


def test_windows_style_fd_identity_mismatch_verifies_real_bytes(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows can report incomparable fd/path inode IDs for identical files.

    A second independent digest authenticates the bytes; a blind skip of the
    cross-API identity check would silently admit concurrent replacements.
    """
    from types import SimpleNamespace

    from kicad_mcp.project import incremental_state as module

    original_fstat = module.os.fstat

    def incomparable_fd_identity(fd: int) -> SimpleNamespace:
        stat = original_fstat(fd)
        return SimpleNamespace(
            st_dev=stat.st_dev,
            st_ino=stat.st_ino + 100_000,
            st_size=stat.st_size,
            st_mtime_ns=stat.st_mtime_ns,
            st_ctime_ns=stat.st_ctime_ns,
        )

    with monkeypatch.context() as patch:
        patch.setattr(module.os, "fstat", incomparable_fd_identity)
        actual = source_digests(project, SOURCES)
    assert actual == source_digests(project, SOURCES)


def test_fd_identity_mismatch_rejects_changed_bytes_on_reopen(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from kicad_mcp.project import incremental_state as module

    original_fstat = module.os.fstat
    original_digest = module.hashlib.file_digest
    target = project / "main.kicad_pcb"
    calls = 0

    def incomparable_fd_identity(fd: int) -> SimpleNamespace:
        stat = original_fstat(fd)
        return SimpleNamespace(
            st_dev=stat.st_dev,
            st_ino=stat.st_ino + 100_000,
            st_size=stat.st_size,
            st_mtime_ns=stat.st_mtime_ns,
            st_ctime_ns=stat.st_ctime_ns,
        )

    def changed_while_confirming(stream, algorithm):
        nonlocal calls
        calls += 1
        result = original_digest(stream, algorithm)
        if calls == 2:
            target.write_bytes(b"(kicad_pcb (externally changed in read))")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(module.os, "fstat", incomparable_fd_identity)
        patch.setattr(module.hashlib, "file_digest", changed_while_confirming)
        with pytest.raises(StateRebuildRequiredError, match="changed during read"):
            module.source_digests(project, SOURCES)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("generation", -1),
        ("generation", True),
        ("generation", "2"),
        ("source_hashes", []),
        ("entity_hashes", None),
        ("journal", {}),
        ("derived_dependencies", None),
    ],
)
def test_invalid_persisted_metadata_types_rejected(
    project: Path, field: str, value: object
) -> None:
    state = _state(project)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    document = json.loads(path.read_text())
    document[field] = value
    path.write_text(json.dumps(document))
    with pytest.raises(StateRebuildRequiredError, match="snapshot cannot"):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


@pytest.mark.parametrize("bad_record", [None, {}, {"generation": True, "work_units": 1}])
def test_corrupt_journal_item_never_trusted(project: Path, bad_record: object) -> None:
    state = _state(project)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    document = json.loads(path.read_text())
    document["journal"] = [bad_record]
    document["generation"] = 1
    path.write_text(json.dumps(document))
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


@pytest.mark.parametrize(
    "bad_dependencies",
    [
        {"": {"bad-id": "a" * 64}},
        {"analysis": {}},
        {"analysis": []},
        {"analysis": {"unknown-entity": "b" * 64}},
    ],
)
def test_untrusted_analysis_dependency_stamp_does_not_survive_restart(
    project: Path, bad_dependencies: object
) -> None:
    state = _state(project)
    path = project / ".kicad-mcp-cache" / "graph.json"
    state.save_atomic(path)
    document = json.loads(path.read_text())
    document["derived_dependencies"] = bad_dependencies
    path.write_text(json.dumps(document))
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )


@pytest.mark.parametrize(
    "dependencies",
    [
        (),
        ("unknown-entity",),
        ("same", "same"),
    ],
)
def test_derived_analysis_scope_must_be_explicit(
    project: Path, dependencies: tuple[str, ...]
) -> None:
    state = _state(project)
    with pytest.raises(StateRebuildRequiredError):
        state.stamp_derived("analysis", dependencies)


def test_sidecar_symlink_directory_and_wrong_suffix_rejected(project: Path, tmp_path: Path) -> None:
    state = _state(project)
    target = tmp_path / "different-cache"
    target.mkdir()
    cache = project / ".kicad-mcp-cache"
    cache.symlink_to(target, target_is_directory=True)
    with pytest.raises(StateRebuildRequiredError, match="symlinked"):
        state.save_atomic(cache / "graph.json")
    cache.unlink()
    with pytest.raises(StateRebuildRequiredError, match="dedicated JSON"):
        state.save_atomic(project / ".kicad-mcp-cache" / "graph.txt")


def test_missing_required_compatibility_identity_rejected(project: Path) -> None:
    graph = _circuit()
    with pytest.raises(StateRebuildRequiredError, match="compatibility identity"):
        PersistentProjectState.rebuild(project, SOURCES, graph, compatibility_key=" ")


def test_fd_identity_mismatch_rejects_identical_path_metadata_but_different_digest(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Byte checks cannot be replaced with size/mtime checks on Windows."""
    from types import SimpleNamespace

    from kicad_mcp.project import incremental_state as module

    original_fstat = module.os.fstat
    original_digest = module.hashlib.file_digest
    calls = 0

    def incompatible_inode(fd: int) -> SimpleNamespace:
        stat = original_fstat(fd)
        return SimpleNamespace(
            st_dev=stat.st_dev,
            st_ino=stat.st_ino + 100_000,
            st_size=stat.st_size,
            st_mtime_ns=stat.st_mtime_ns,
            st_ctime_ns=stat.st_ctime_ns,
        )

    def forged_second_read(stream, algorithm):
        nonlocal calls
        calls += 1
        if calls == 2:
            import hashlib

            return hashlib.sha256(b"altered native bytes")
        return original_digest(stream, algorithm)

    with monkeypatch.context() as patch:
        patch.setattr(module.os, "fstat", incompatible_inode)
        patch.setattr(module.hashlib, "file_digest", forged_second_read)
        with pytest.raises(StateRebuildRequiredError, match="changed during read"):
            source_digests(project, SOURCES)


def test_file_modified_while_descriptor_open_is_rejected(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from kicad_mcp.project import incremental_state as module

    original_fstat = module.os.fstat
    calls = 0

    def changing_descriptor_metadata(fd: int) -> SimpleNamespace:
        nonlocal calls
        calls += 1
        stat = original_fstat(fd)
        return SimpleNamespace(
            st_dev=stat.st_dev,
            st_ino=stat.st_ino,
            st_size=stat.st_size + (1 if calls == 2 else 0),
            st_mtime_ns=stat.st_mtime_ns,
            st_ctime_ns=stat.st_ctime_ns,
        )

    with monkeypatch.context() as patch:
        patch.setattr(module.os, "fstat", changing_descriptor_metadata)
        with pytest.raises(StateRebuildRequiredError, match="changed during read"):
            source_digests(project, SOURCES)


def test_source_disappears_during_read_is_rejected(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.project import incremental_state as module

    real_open = module.os.open
    real_stat = module.Path.stat
    target = project / "main.kicad_pcb"
    opened = False

    def record_open(path: Path, *args: object, **kwargs: object) -> int:
        nonlocal opened
        fd = real_open(path, *args, **kwargs)
        opened = opened or path == target
        return fd

    def disappear_once_opened(path: Path, *args: object, **kwargs: object):
        # Path.is_symlink() calls Path.stat() on Python 3.13 but not on 3.14,
        # so key the deletion on the open instead of counting stat calls.
        if path == target and opened:
            raise FileNotFoundError("simulated concurrent deletion")
        return real_stat(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(module.os, "open", record_open)
        patch.setattr(module.Path, "stat", disappear_once_opened)
        with pytest.raises(StateRebuildRequiredError, match="disappeared"):
            source_digests(project, SOURCES)


def test_incremental_state_validation_helper_branches(tmp_path: Path) -> None:
    from kicad_mcp.project import incremental_state as module

    # 1. line 273: document not a dict
    with pytest.raises(ValueError, match="not an object"):
        module._validate_document_header("string-not-dict", tmp_path, "k", "c")

    # 2. line 295: graph.project_key mismatch
    graph = module.EngineeringGraph(project_key="project-1")
    graph_doc = graph.to_document()
    with pytest.raises(ValueError, match="Engineering Graph project identity mismatch"):
        module._load_verified_graph(graph_doc, "project-2", ())

    # 3. line 328: tracked source list changed
    meta_doc = {
        "source_hashes": {"main.kicad_sch": "h1"},
        "entity_hashes": {},
        "generation": 0,
        "journal": [],
        "derived_dependencies": {},
    }
    with pytest.raises(ValueError, match="tracked source list changed"):
        module._validate_state_metadata_and_hashes(
            meta_doc, graph, ("main.kicad_sch", "other.kicad_sch")
        )


@pytest.mark.parametrize("transition", ["clone", "reopen", "rebuild", "upgrade"])
def test_edit_token_cannot_cross_state_lifetime(project: Path, transition: str) -> None:
    original = _state(project)
    token = original.prepare_native_edit()
    target = project
    if transition == "clone":
        target = project.parent / f"{project.name}-clone"
        target.mkdir()
        for name in SOURCES:
            (target / name).write_bytes((project / name).read_bytes())
        current = _state(target)
    elif transition == "reopen":
        path = project / ".kicad-mcp-cache" / "graph.json"
        original.save_atomic(path)
        current = PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
        )
    else:
        compatibility = COMPATIBILITY_KEY if transition == "rebuild" else "parser-v2"
        current = PersistentProjectState.rebuild(
            project,
            SOURCES,
            _circuit(),
            compatibility_key=compatibility,
        )
    assert current.project_key == original.project_key
    assert current.source_hashes == original.source_hashes
    assert current.generation == original.generation
    before = _circuit()
    after = _circuit()
    after.components["R1"] = replace(after.components["R1"], value="12k")
    fresh_token = current.prepare_native_edit()
    (target / SOURCES[0]).write_text("(kicad_sch (version 20250114) (R1 12k))")
    expected = source_digests(target, SOURCES)
    initial = current.to_document()
    with pytest.raises(StateRebuildRequiredError, match="stale"):
        current.apply_native_edit(token, before, after, expected_new_hashes=expected)
    assert current.to_document() == initial
    assert (
        current.apply_native_edit(
            fresh_token,
            before,
            after,
            expected_new_hashes=expected,
        ).work_units
        == 1
    )
    assert current.graph.to_document() == graph_from_circuit(after).to_document()


PCB_A = "10000000-0000-4000-8000-000000000001"
PCB_B = "10000000-0000-4000-8000-000000000002"


def _physical_board(x: int = 10) -> str:
    return (
        "(kicad_pcb (version 20241229)"
        f'(footprint "Test:R" (uuid "{PCB_A}") (layer "F.Cu") (at {x} 20 90) '
        '(property "Reference" "REF**") (property "Value" "10k") '
        '(pad "1" smd rect (at 1 2) (size 1 1) (layers "F.Cu") (net 1 "GND")))'
        f'(footprint "Test:R" (uuid "{PCB_B}") (layer "F.Cu") (at 30 40) '
        '(property "Reference" "REF**") (property "Value" "10k"))'
        "(segment (start 0 0) (end 1 1)))"
    )


def _physical_state(project: Path) -> tuple[PersistentProjectState, NativeHierarchySnapshot]:
    from kicad_mcp.project.incremental_state import (
        NativeHierarchySnapshot,
        capture_native_pcb,
    )

    (project / "main.kicad_pcb").write_bytes(_physical_board().encode())
    hierarchy = NativeHierarchySnapshot(
        project, tuple(source_digests(project, SOURCES).items()), _circuit()
    )
    physical = capture_native_pcb(project, "main.kicad_pcb", SOURCES)
    state = PersistentProjectState.rebuild_native(
        hierarchy, compatibility_key=COMPATIBILITY_KEY, pcb_snapshot=physical
    )
    return state, hierarchy


def test_physical_state_bounded_placement_and_verified_reopen(project: Path) -> None:
    from kicad_mcp.project.incremental_state import capture_native_pcb

    state, hierarchy = _physical_state(project)
    assert state.graph.schema_version == 2
    footprints = state.graph.entities_of_kind(GraphEntityKind.PCB_FOOTPRINT)
    assert len(footprints) == 2
    by_uuid = {item.native_links[0].uuid: item for item in footprints}
    changed, stable = by_uuid[PCB_A], by_uuid[PCB_B]
    state.stamp_derived("physical", (changed.entity_id,))
    state.stamp_derived(
        "schematic", (canonical_entity_id(PROJECT_KEY, GraphEntityKind.COMPONENT, "R1"),)
    )
    token = state.prepare_native_edit()
    (project / "main.kicad_pcb").write_bytes(_physical_board(11).encode())
    after = capture_native_pcb(project, "main.kicad_pcb", SOURCES)
    entry = state.apply_pcb_placement(token, after, native_uuid=PCB_A, x_mm=11, y_mm=20)
    assert entry.updated_entities == (changed.entity_id,)
    assert entry.work_units == 1
    assert state.graph.entities[stable.entity_id] is stable
    assert state.graph.entities[changed.entity_id].attributes["x_mm"] == 11
    assert not state.derived_is_current("physical")
    assert not state.derived_is_current("schematic")
    fresh_hierarchy = NativeHierarchySnapshot(project, after.source_hashes, hierarchy.circuit)
    clean = PersistentProjectState.rebuild_native(
        fresh_hierarchy, compatibility_key=COMPATIBILITY_KEY, pcb_snapshot=after
    )
    assert clean.graph.to_document() == state.graph.to_document()
    assert clean.entity_hashes == state.entity_hashes
    path = project / ".kicad-mcp-cache/graph.json"
    state.save_atomic(path)
    loaded = PersistentProjectState.load_verified(
        project,
        path,
        project_key=PROJECT_KEY,
        native_sources=SOURCES,
        compatibility_key=COMPATIBILITY_KEY,
        native_snapshot=fresh_hierarchy,
        pcb_snapshot=after,
    )
    assert loaded.to_document() == state.to_document()
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
            native_snapshot=fresh_hierarchy,
        )


@pytest.mark.parametrize("change", ["track", "pad", "rotation", "other_footprint", "wrong_target"])
def test_physical_unsupported_changes_require_rebuild(project: Path, change: str) -> None:
    from kicad_mcp.project.incremental_state import capture_native_pcb

    state, _ = _physical_state(project)
    token = state.prepare_native_edit()
    old = state.to_document()
    text = _physical_board(11)
    changes = {
        "track": ("(end 1 1)", "(end 2 1)"),
        "pad": ('(pad "1" smd rect (at 1 2)', '(pad "1" smd rect (at 2 2)'),
        "rotation": ("(at 11 20 90)", "(at 11 20 45)"),
        "other_footprint": ("(at 30 40)", "(at 31 40)"),
        "wrong_target": ("(at 11 20 90)", "(at 12 20 90)"),
    }
    text = text.replace(*changes[change], 1)
    (project / "main.kicad_pcb").write_bytes(text.encode())
    after = capture_native_pcb(project, "main.kicad_pcb", SOURCES)
    with pytest.raises(StateRebuildRequiredError):
        state.apply_pcb_placement(token, after, native_uuid=PCB_A, x_mm=11, y_mm=20)
    assert state.to_document() == old


def test_physical_snapshot_rejects_unrecognized_source_and_clears_index(project: Path) -> None:
    from kicad_mcp.pcb.footprint_index import FileFootprintIndex
    from kicad_mcp.project.incremental_state import capture_native_pcb

    path = project / "main.kicad_pcb"
    path.write_bytes(_physical_board().encode())
    index = FileFootprintIndex()
    before = capture_native_pcb(project, path.name, SOURCES, index=index)
    assert len(before.records) == 2
    assert not (project / ".kicad-mcp-cache").exists()
    path.write_bytes(_physical_board().replace("20241229", "20990101").encode())
    with pytest.raises(StateRebuildRequiredError):
        capture_native_pcb(project, path.name, SOURCES, index=index)
    path.write_bytes(_physical_board().encode())
    assert index.refresh(path, _physical_board()).work_units == 2


def test_physical_v2_document_rejects_v1_disguise(project: Path) -> None:
    from kicad_mcp.ir.engineering_graph import EngineeringGraph

    state, _ = _physical_state(project)
    document = state.graph.to_document()
    assert EngineeringGraph.from_document(document).to_document() == document
    document["schema_version"] = 1
    with pytest.raises(ValueError, match="schema v2"):
        EngineeringGraph.from_document(document)
    # Legacy graph output remains v1 and its IDs are untouched.
    legacy = graph_from_circuit(_circuit())
    assert legacy.schema_version == 1
    assert all(state.graph.entities[key] == entity for key, entity in legacy.entities.items())


def test_missing_pcb_evicts_index(project: Path) -> None:
    from kicad_mcp.pcb.footprint_index import FileFootprintIndex
    from kicad_mcp.project.incremental_state import capture_native_pcb

    path = project / "main.kicad_pcb"
    path.write_bytes(_physical_board().encode())
    index = FileFootprintIndex()
    capture_native_pcb(project, path.name, SOURCES, index=index)
    path.unlink()
    with pytest.raises(StateRebuildRequiredError):
        capture_native_pcb(project, path.name, SOURCES, index=index)
    path.write_bytes(_physical_board().encode())
    assert index.refresh(path, _physical_board()).work_units == 2


@pytest.mark.parametrize("field", ["pcb_board_name", "pcb_context_sha256", "graph_schema_version"])
def test_physical_sidecar_rejects_scope_tampering(project: Path, field: str) -> None:
    from kicad_mcp.project.incremental_state import capture_native_pcb

    state, hierarchy = _physical_state(project)
    physical = capture_native_pcb(project, "main.kicad_pcb", SOURCES)
    path = project / ".kicad-mcp-cache/graph.json"
    state.save_atomic(path)
    document = json.loads(path.read_text())
    document[field] = "wrong"
    path.write_text(json.dumps(document))
    with pytest.raises(StateRebuildRequiredError):
        PersistentProjectState.load_verified(
            project,
            path,
            project_key=PROJECT_KEY,
            native_sources=SOURCES,
            compatibility_key=COMPATIBILITY_KEY,
            native_snapshot=hierarchy,
            pcb_snapshot=physical,
        )


def test_physical_edit_rejects_stale_token_and_snapshot(project: Path) -> None:
    from kicad_mcp.project.incremental_state import capture_native_pcb

    state, _ = _physical_state(project)
    before = capture_native_pcb(project, "main.kicad_pcb", SOURCES)
    token = state.prepare_native_edit()
    (project / "main.kicad_pcb").write_bytes(_physical_board(11).encode())
    after = capture_native_pcb(project, "main.kicad_pcb", SOURCES)
    with pytest.raises(StateRebuildRequiredError, match="snapshot identity"):
        state.apply_pcb_placement(token, before, native_uuid=PCB_A, x_mm=11, y_mm=20)
    state.apply_pcb_placement(token, after, native_uuid=PCB_A, x_mm=11, y_mm=20)
    with pytest.raises(StateRebuildRequiredError, match="stale edit token"):
        state.apply_pcb_placement(token, after, native_uuid=PCB_A, x_mm=11, y_mm=20)
