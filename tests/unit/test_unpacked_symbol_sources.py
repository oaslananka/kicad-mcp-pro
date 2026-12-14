"""Native symbol directory input must remain read-only and identity checked."""

from pathlib import Path

import pytest

from kicad_mcp.library import catalog
from kicad_mcp.library.symbol_sources import configured_library, find_member
from kicad_mcp.tools import schematic

BASE = """(kicad_symbol_lib (version 20251024) (generator "pytest")
(symbol "Base" (property "Description" "base device")
(symbol "Base_1_1" (pin passive line (at 0 2.54 270) (length 2.54)
(name "A") (number "1")))))"""
DERIVED = """(kicad_symbol_lib (version 20251024) (generator "pytest")
(symbol "Derived" (extends "Base") (property "Value" "Derived")))"""


def test_directory_member_and_inheritance(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = tmp_path / "Test.kicad_symdir"
    directory.mkdir()
    base = directory / "Base.kicad_sym"
    base.write_text(BASE, encoding="utf-8")
    derived = directory / "derived.kicad_sym"
    derived.write_text(DERIVED, encoding="utf-8")
    monkeypatch.setattr(schematic, "_get_symbol_library_dir", lambda: tmp_path)
    assert configured_library(tmp_path, "Test") == directory
    member = find_member(directory, "Derived")
    # Case-insensitive filesystems may resolve the requested spelling directly.
    assert member is not None and member.samefile(derived)
    assert schematic.get_pin_positions("Test", "Derived", 10, 20) == {"1": (10, 17.46)}
    assert schematic.get_pin_metadata("Test", "Derived") == {"1": {"name": "A", "etype": "passive"}}
    block = schematic.load_lib_symbol("Test", "Derived")
    assert block is not None and '(symbol "Test:Derived"' in block
    assert '(symbol "Derived_1_1"' in block and "(extends" not in block
    index = catalog.build_symbol_index({"Test": directory})
    assert set(index) == {"Test:Base", "Test:Derived"}
    monkeypatch.setattr(catalog, "symbol_library_files", lambda: {"Test": directory})
    text = catalog.read_symbol_file("Test")
    assert text is not None and '(symbol "Base"' in text and '(symbol "Derived"' in text
    assert base.read_text() == BASE and derived.read_text() == DERIVED


@pytest.mark.parametrize("base_name", ["Missing", "Derived"])
def test_unpacked_unresolved_or_cyclic_parent_is_not_a_symbol(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base_name: str
) -> None:
    directory = tmp_path / "Test.kicad_symdir"
    directory.mkdir()
    (directory / "Derived.kicad_sym").write_text(
        DERIVED.replace('(extends "Base")', f'(extends "{base_name}")'), encoding="utf-8"
    )
    monkeypatch.setattr(schematic, "_get_symbol_library_dir", lambda: tmp_path)
    assert schematic.load_lib_symbol("Test", "Derived") is None
    assert not schematic.get_pin_positions("Test", "Derived", 0, 0)


def test_unpacked_member_paths_and_packed_precedence(tmp_path: Path) -> None:
    directory = tmp_path / "Test.kicad_symdir"
    directory.mkdir()
    outside = tmp_path / "Base.kicad_sym"
    outside.write_text(BASE, encoding="utf-8")
    assert find_member(directory, "../Base") is None
    assert find_member(directory, r"..\Base") is None
    assert configured_library(tmp_path, "../Test") is None
    try:
        (directory / "Base.kicad_sym").symlink_to(outside)
    except OSError:
        pytest.skip("Symlinks unavailable")
    assert find_member(directory, "Base") is None
    packed = tmp_path / "Test.kicad_sym"
    packed.write_text(BASE, encoding="utf-8")
    assert configured_library(tmp_path, "Test") == packed


def test_unpacked_member_content_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = tmp_path / "Test.kicad_symdir"
    directory.mkdir()
    (directory / "Derived.kicad_sym").write_text(BASE, encoding="utf-8")
    monkeypatch.setattr(schematic, "_get_symbol_library_dir", lambda: tmp_path)
    assert schematic.load_lib_symbol("Test", "Derived") is None
    assert schematic.get_pin_positions("Test", "Derived", 0, 0) == {}


def test_directory_index_invalidated_on_member_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "Test.kicad_symdir"
    directory.mkdir()
    member = directory / "Base.kicad_sym"
    member.write_text(BASE, encoding="utf-8")
    monkeypatch.setattr(catalog, "symbol_library_files", lambda: {"Test": directory})
    monkeypatch.setattr(catalog, "_symbol_index", None)
    monkeypatch.setattr(catalog, "_symbol_index_signature", None)
    assert catalog.get_symbol_index()["Test:Base"]["description"] == "base device"
    member.write_text(BASE.replace("base device", "changed device"), encoding="utf-8")
    assert catalog.get_symbol_index()["Test:Base"]["description"] == "changed device"
    child = directory / "Derived.kicad_sym"
    child.write_text(DERIVED, encoding="utf-8")
    assert set(catalog.get_symbol_index()) == {"Test:Base", "Test:Derived"}
    member.unlink()
    assert set(catalog.get_symbol_index()) == {"Test:Derived"}


def test_directory_library_resolved_from_project_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "Test.kicad_symdir"
    directory.mkdir()
    (directory / "Base.kicad_sym").write_text(BASE, encoding="utf-8")
    (tmp_path / "sym-lib-table").write_text(
        '(sym_lib_table (lib (name "Custom")(type "KiCad")'
        '(uri "${KIPRJMOD}/Test.kicad_symdir")(options "")(descr "")))',
        encoding="utf-8",
    )
    monkeypatch.setattr(schematic, "_schematic_project_dir", lambda: tmp_path)
    monkeypatch.setattr(schematic, "_get_symbol_library_dir", lambda: tmp_path / "other")
    assert schematic.get_pin_positions("Custom", "Base", 10, 20) == {"1": (10, 17.46)}


def test_directory_discovery_and_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    root = tmp_path / "symbols"
    directory = root / "Test.kicad_symdir"
    directory.mkdir(parents=True)
    (directory / "Base.kicad_sym").write_text(BASE, encoding="utf-8")
    (directory / "Derived.kicad_sym").write_text(DERIVED, encoding="utf-8")
    monkeypatch.setattr(catalog, "get_config", lambda: SimpleNamespace(symbol_library_dir=root))
    monkeypatch.setattr(catalog, "active_project_dir", lambda: tmp_path)
    monkeypatch.setattr(catalog, "lib_table_paths", lambda *_: [])
    assert catalog.symbol_library_files() == {"Test": directory}
    assert catalog.build_symbol_index()["Test:Base"]["description"] == "base device"
    assert set(schematic._library_symbols_from_file(directory)) == {"Base", "Derived"}
    monkeypatch.setattr(schematic, "_symbol_library_file", lambda _: None)
    assert schematic.get_pin_metadata("Test", "Base", sch_dir=tmp_path) == {
        "1": {"name": "A", "etype": "passive"}
    }


def test_catalog_unreadable_or_unrecognized_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing = tmp_path / "missing.kicad_sym"
    # File disappears after enumeration; catalog search remains usable.
    assert catalog.build_symbol_index({"Test": missing}) == {}
    source = tmp_path / "Other"
    source.mkdir()
    monkeypatch.setattr(catalog, "symbol_library_files", lambda: {"Other": source})
    assert catalog.read_symbol_file("Other") is None
    assert catalog._source_signature("Missing", missing) == ("Missing", missing, None, None, None)
