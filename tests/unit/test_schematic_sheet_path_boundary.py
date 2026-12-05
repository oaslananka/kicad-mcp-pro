"""Serialized child references must never cause reads outside the project."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp.schematic import instance_paths, references
from tests.unit.test_schematic_hierarchy_authoring_service import _pin_service, _TextStore

ROOT = "11111111-1111-1111-1111-111111111111"
CHILD = "22222222-2222-2222-2222-222222222222"
LINK = "33333333-3333-3333-3333-333333333333"


def _sheet(filename: str, uuid: str = LINK) -> str:
    escaped = filename.replace("\\", "\\\\").replace('"', '\\"')
    return (
        f'(sheet (at 10 10) (size 20 20) (uuid "{uuid}") '
        f'(property "Sheetname" "child" (at 10 10 0)) '
        f'(property "Sheetfile" "{escaped}" (at 10 12 0)))'
    )


def _document(uuid: str, *nodes: str) -> str:
    return f'(kicad_sch (version 20231120) (uuid "{uuid}") {" ".join(nodes)})\n'


@pytest.fixture(params=["relative", "absolute", "symlink", "windows", "drive-relative", "rooted"])
def untrusted_link(tmp_path: Path, request: pytest.FixtureRequest) -> tuple[Path, Path, str]:
    project = tmp_path / "project"
    project.mkdir()
    root = project / "top.kicad_sch"
    outside = tmp_path / "outside.kicad_sch"
    outside.write_text(
        _document(CHILD, '(hierarchical_label "FIXTURE" (shape input))'), encoding="utf-8"
    )
    if request.param == "symlink":
        alias = project / "alias.kicad_sch"
        try:
            alias.symlink_to(outside)
        except (OSError, NotImplementedError):
            pytest.skip("Symlinks unavailable")
        filename = alias.name
    else:
        filename = {
            "relative": "../outside.kicad_sch",
            "absolute": str(outside),
            "windows": r"C:\outside.kicad_sch",
            "drive-relative": "C:outside.kicad_sch",
            "rooted": r"\outside.kicad_sch",
        }[request.param]
    root.write_text(_document(ROOT, _sheet(filename)), encoding="utf-8")
    return root, outside, filename


def test_pin_import_blocks_untrusted_link_before_read_or_write(untrusted_link) -> None:
    root, _outside, _filename = untrusted_link
    before = root.read_text(encoding="utf-8")
    store = _TextStore({root.name: before})
    reads: list[Path] = []

    def read(path: Path) -> str:
        reads.append(path)
        return before if path == root else '(hierarchical_label "FIXTURE" (shape input))'

    service = replace(_pin_service(store, root), read_text=read)
    result = service.import_sheet_pins(None, True, False)
    assert reads == [root]
    assert store.writes == []
    assert "blocked" in result.lower()
    assert "FIXTURE" not in result
    assert str(root.parent.parent) not in result


def test_instance_walks_and_reference_discovery_do_not_read_untrusted_links(
    untrusted_link, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, outside, _filename = untrusted_link
    reads: list[Path] = []

    def read(path: Path) -> str | None:
        reads.append(path)
        return path.read_text(encoding="utf-8") if path == root else _document(CHILD)

    monkeypatch.setattr(instance_paths, "_read", read)
    monkeypatch.setattr(references, "_read", read)
    assert instance_paths.find_instance_path(root, outside) is None
    assert instance_paths.find_instance_path(root, root.parent / "missing.kicad_sch") is None
    assert instance_paths.project_instance_paths(root) == {f"/{ROOT}"}
    assert references.hierarchy_files(root) == [root]
    assert set(reads) == {root}


def test_adapter_discovery_blocks_untrusted_link_before_load(
    untrusted_link, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import schematic

    root, _outside, filename = untrusted_link
    loaded: list[Path] = []

    def load(path: Path) -> object:
        loaded.append(path)
        children = [{"name": "child", "filename": filename}] if path == root else []
        return SimpleNamespace(
            sheets=SimpleNamespace(get_sheet_hierarchy=lambda: {"root": {"children": children}})
        )

    monkeypatch.setattr(schematic, "_load_kicad_schematic", load)
    assert schematic._iter_child_sheet_paths(root) == []
    assert loaded == [root]


def test_nested_in_project_parent_reference_and_cycle_are_preserved(tmp_path: Path) -> None:
    root = tmp_path / "top.kicad_sch"
    nested = tmp_path / "nested" / "child.kicad_sch"
    nested.parent.mkdir()
    shared = tmp_path / "shared.kicad_sch"
    root.write_text(_document(ROOT, _sheet("nested/child.kicad_sch")), encoding="utf-8")
    nested.write_text(_document(CHILD, _sheet("../shared.kicad_sch", CHILD)), encoding="utf-8")
    shared.write_text(_document(CHILD, _sheet("top.kicad_sch", ROOT)), encoding="utf-8")
    assert instance_paths.find_instance_path(root, shared) == f"/{ROOT}/{LINK}/{CHILD}"
    assert instance_paths.project_instance_paths(root) == {
        f"/{ROOT}",
        f"/{ROOT}/{LINK}",
        f"/{ROOT}/{LINK}/{CHILD}",
    }
    assert references.hierarchy_files(root) == [root, nested, shared]


def test_validation_contracts_do_not_read_untrusted_child(
    untrusted_link, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import schematic, validation

    root, _outside, filename = untrusted_link
    reads: list[Path] = []

    def parse(path: Path) -> dict[str, object]:
        reads.append(path)
        return {}

    def labels(path: Path) -> set[str]:
        reads.append(path)
        return {"FIXTURE"}

    monkeypatch.setattr(schematic, "parse_schematic_file", parse)
    monkeypatch.setattr(validation, "_hierarchical_labels", labels)
    assert validation._empty_child_sheet_ids(root) == set()
    pages: list[tuple[str, Path]] = []
    keys: dict[Path, set[str]] = {}
    available: set[str] = set()
    blocked: list[str] = []
    failures: list[str] = []
    validation._process_sheet_contracts(
        root,
        [{"name": "child", "filename": filename, "pins": []}],
        pages,
        keys,
        available,
        blocked,
        failures,
    )
    assert reads == []
    assert not pages and not keys and not available and not failures
    assert len(blocked) == 1 and "unsafe" in blocked[0].lower()
    assert str(root.parent.parent) not in blocked[0]


def test_nested_adapter_discovery_preserves_inside_links_and_rejects_cycles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import schematic

    root = tmp_path / "project" / "top.kicad_sch"
    nested = root.parent / "sub" / "child.kicad_sch"
    shared = root.parent / "shared.kicad_sch"
    outside = tmp_path / "outside.kicad_sch"
    nested.parent.mkdir(parents=True)
    for file in (root, nested, shared, outside):
        file.write_text(_document(ROOT), encoding="utf-8")
    links = {
        root: [{"name": "sub", "filename": "sub/child.kicad_sch"}],
        nested: [
            {"name": "shared", "filename": "../shared.kicad_sch"},
            {"name": "outside", "filename": "../../outside.kicad_sch"},
        ],
        shared: [{"name": "cycle", "filename": "top.kicad_sch"}],
    }
    loaded: list[Path] = []

    def load(path: Path) -> object:
        loaded.append(path)
        return SimpleNamespace(
            sheets=SimpleNamespace(get_sheet_hierarchy=lambda: {"root": {"children": links[path]}})
        )

    monkeypatch.setattr(schematic, "_load_kicad_schematic", load)
    assert schematic._iter_child_sheet_paths(root) == [("sub", nested), ("sub/shared", shared)]
    assert loaded == [root, nested, shared]
