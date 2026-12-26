from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
from types import ModuleType

import pytest


def _module() -> ModuleType:
    spec = importlib.util.find_spec("kicad_mcp.library.catalog")
    assert spec is not None, "Library catalog service module must be extracted"
    return importlib.import_module("kicad_mcp.library.catalog")


def _service(tmp_path: Path):  # type: ignore[no-untyped-def]
    module = _module()
    symbol_dir = tmp_path / "symbols"
    symbol_dir.mkdir()
    (symbol_dir / "Device.kicad_sym").write_text("(kicad_symbol_lib)", encoding="utf-8")
    (symbol_dir / "MCU.kicad_sym").write_text("(kicad_symbol_lib)", encoding="utf-8")

    fp_a = tmp_path / "Resistor_SMD.pretty"
    fp_b = tmp_path / "Package_SO.pretty"
    fp_a.mkdir()
    fp_b.mkdir()
    (fp_a / "R_0805.kicad_mod").write_text(
        '(footprint "R_0805" (model "R_0805.wrl"))', encoding="utf-8"
    )
    (fp_a / "R_0603.kicad_mod").write_text('(footprint "R_0603")', encoding="utf-8")

    symbol_content = """(kicad_symbol_lib
  (symbol "R"
    (property "Description" "Resistor")
    (property "ki_keywords" "resistor R")
    (property "Datasheet" "https://example.com/r.pdf")
    (property "Footprint" "Resistor_SMD:R_0805")
    (pin passive line (name "A") (number "1"))
    (pin passive line (name "B") (number "2")))
  (symbol "R_Alias"
    (extends "R")))"""
    indexes = [
        {
            "Device:R": {
                "library": "Device",
                "name": "R",
                "description": "Resistor",
                "keywords": "resistor R",
            },
            "Device:R_Alias": {
                "library": "Device",
                "name": "R_Alias",
                "description": "Alias resistor",
                "keywords": "alias",
                "alias": "R",
            },
            "MCU:Controller": {
                "library": "MCU",
                "name": "Controller",
                "description": "Microcontroller",
                "keywords": "mcu",
            },
        }
    ]
    rebuild_calls: list[str] = []

    def read_symbol_file(library: str) -> str | None:
        return symbol_content if library == "Device" else None

    def rebuild_symbol_index() -> int:
        rebuild_calls.append("rebuild")
        return len(indexes[0])

    def footprint_file(library: str, footprint: str) -> Path:
        return {"Resistor_SMD": fp_a, "Package_SO": fp_b}.get(
            library, tmp_path / "missing"
        ) / f"{footprint}.kicad_mod"

    service = module.LibraryCatalogService(
        symbol_library_dir=lambda: symbol_dir,
        footprint_library_dirs=lambda: {"Resistor_SMD": fp_a, "Package_SO": fp_b},
        get_symbol_index=lambda: indexes[0],
        read_symbol_file=read_symbol_file,
        rebuild_symbol_index=rebuild_symbol_index,
        footprint_file=footprint_file,
        max_items_per_response=lambda: 1,
    )
    return service, rebuild_calls


def test_list_libraries_preserves_sorted_names_and_limits(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    text = service.list_libraries()
    assert text == "\n".join(
        [
            "Symbol libraries (2 total):",
            "- Device",
            "- MCU",
            "",
            "Footprint libraries (2 total):",
            "- Package_SO.pretty",
            "- Resistor_SMD.pretty",
        ]
    )


def test_search_symbols_preserves_validation_filter_pagination_and_rendering(
    tmp_path: Path,
) -> None:
    service, _ = _service(tmp_path)
    assert service.search_symbols("R", page=0) == "page must be >= 1."
    assert service.search_symbols("R", page_size=0) == "page_size must be >= 1."
    assert service.search_symbols("missing") == "No symbols matched 'missing'."
    assert (
        service.search_symbols("R", library_filter="Device", page=3, page_size=1)
        == "Page 3 exceeds total pages (2)."
    )

    first = service.search_symbols("R", library_filter="device", page=1, page_size=1)
    assert "Symbol matches for 'R' (page 1/2, 1 shown, 2 total):" in first
    assert "- Device:R - Resistor [keywords: resistor R]" in first
    assert "... and 1 more matches (use page=2)" in first

    second = service.search_symbols("R", library_filter="Device", page=2, page_size=1)
    assert "- Device:R_Alias (alias: R) - Alias resistor [keywords: alias]" in second


def test_search_symbols_multi_word_query_matches_terms_across_fields(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    # "R_Alias" has name "R_Alias", description "Alias resistor", keywords "alias".
    # "alias resistor" requires both terms; "alias" appears in name/keywords and
    # "resistor" appears in the description, so AND-across-terms / OR-across-fields
    # matches even though no single field contains the whole phrase.
    text = service.search_symbols("alias resistor", library_filter="Device")
    assert "- Device:R_Alias (alias: R) - Alias resistor [keywords: alias]" in text
    # "Device:R" has neither "alias" in any field, so it must be excluded.
    assert "- Device:R -" not in text


def test_search_symbols_multi_word_query_excludes_when_a_term_is_absent(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    # "resistor" matches R and R_Alias, but "microcontroller" appears in no matching
    # field of those symbols, so the AND semantics yield no match.
    assert (
        service.search_symbols("resistor microcontroller")
        == "No symbols matched 'resistor microcontroller'."
    )


def test_search_symbols_single_word_query_stays_substring(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    # A single term is a plain substring match: "controll" is a substring of
    # "Controller"/"Microcontroller" and matches, exactly as before this change.
    text = service.search_symbols("controll")
    assert "- MCU:Controller - Microcontroller [keywords: mcu]" in text
    assert "- Device:R " not in text


def test_get_symbol_info_preserves_missing_properties_and_inherited_pins(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    assert service.get_symbol_info("Missing", "R") == "Symbol library 'Missing' was not found."
    assert service.get_symbol_info("Device", "Missing") == "Symbol 'Device:Missing' was not found."

    text = service.get_symbol_info("Device", "R")
    assert "Symbol: Device:R" in text
    assert "- Description: Resistor" in text
    assert "- Keywords: resistor R" in text
    assert "- Default footprint: Resistor_SMD:R_0805" in text
    assert "- Datasheet: https://example.com/r.pdf" in text
    assert "- Pins: 2" in text
    assert "  - 1 A (passive)" in text

    alias = service.get_symbol_info("Device", "R_Alias")
    assert "Symbol: Device:R_Alias" in alias
    assert "- Pins: 2" in alias


def test_symbol_pin_parsing_does_not_bleed_between_blocks_and_preserves_duplicates(
    tmp_path: Path,
) -> None:
    service, _ = _service(tmp_path)
    malformed = """(kicad_symbol_lib
  (symbol \"X\"
    (pin passive line (name \"BROKEN\"))
    (pin input line (name \"GOOD\") (number \"1\"))
    (pin output line (name \"DUP\") (number \"1\"))))"""
    object.__setattr__(
        service, "read_symbol_file", lambda library: malformed if library == "Device" else None
    )

    text = service.get_symbol_info("Device", "X")

    assert "- Pins: 2" in text
    assert "  - 1 GOOD (input)" in text
    assert "  - 1 DUP (output)" in text
    assert "BROKEN" not in text


def test_search_footprints_preserves_filter_validation_and_pagination(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    assert service.search_footprints("R", page=0) == "page must be >= 1."
    assert service.search_footprints("R", page_size=0) == "page_size must be >= 1."
    assert service.search_footprints("missing") == "No footprints matched 'missing'."
    text = service.search_footprints("R_", library_filter="resistor", page=1, page_size=1)
    assert "Footprint matches for 'R_' (page 1/2, 1 shown, 2 total):" in text
    assert "... and 1 more matches (use page=2)" in text
    assert service.search_footprints("R_", page=3, page_size=1) == "Page 3 exceeds total pages (2)."


def test_list_rebuild_and_footprint_details_preserve_exact_behavior(tmp_path: Path) -> None:
    service, rebuild_calls = _service(tmp_path)
    listed = service.list_footprints("Resistor_SMD")
    assert listed == "Footprints in Resistor_SMD (2 total):\n- R_0603"
    assert service.list_footprints("Missing") == "Footprint library 'Missing' was not found."

    assert service.rebuild_index() == "Rebuilt the symbol index with 3 entries."
    assert rebuild_calls == ["rebuild"]

    info = service.get_footprint_info("Resistor_SMD", "R_0805")
    footprint_path = tmp_path / "Resistor_SMD.pretty" / "R_0805.kicad_mod"
    expected = f"Footprint: Resistor_SMD:R_0805\n- File: {footprint_path}\n- 3D model: R_0805.wrl"
    assert info == expected
    no_model = service.get_footprint_info("Resistor_SMD", "R_0603")
    assert no_model.endswith("- 3D model: (none)")
    assert service.get_footprint_info("Missing", "X") == "Footprint 'Missing:X' was not found."

    assert service.get_footprint_3d_model("Resistor_SMD", "R_0805") == "R_0805.wrl"
    assert (
        service.get_footprint_3d_model("Resistor_SMD", "R_0603")
        == "Footprint 'Resistor_SMD:R_0603' does not define a 3D model."
    )
    assert service.get_footprint_3d_model("Missing", "X") == "Footprint 'Missing:X' was not found."


def test_get_datasheet_url_preserves_exact_missing_and_match_behavior(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    assert service.get_datasheet_url("Missing", "R") == "Symbol library 'Missing' was not found."
    assert (
        service.get_datasheet_url("Device", "Missing")
        == "No datasheet URL was found for 'Device:Missing'."
    )
    assert service.get_datasheet_url("Device", "R") == "https://example.com/r.pdf"

    no_url = """(kicad_symbol_lib
  (symbol "NoUrl"
    (property "Datasheet" "")))"""
    object.__setattr__(
        service, "read_symbol_file", lambda library: no_url if library == "Device" else None
    )
    assert (
        service.get_datasheet_url("Device", "NoUrl")
        == "No datasheet URL was found for 'Device:NoUrl'."
    )


def test_index_uses_only_own_properties_and_top_level_symbols(tmp_path: Path, monkeypatch) -> None:
    from kicad_mcp.library import catalog

    library = tmp_path / "test.kicad_sym"
    library.write_text(
        r"""(kicad_symbol_lib
          (symbol "Missing" (symbol "Missing_1_1" (property "Description" "nested")))
          (symbol "Next" (property "Description" "a \"quoted\" description")
            (property "ki_keywords" "next keyword"))
          (symbol "Valid_1_1" (property "Description" "real top level")))""",
        encoding="utf8",
    )
    monkeypatch.setattr(catalog, "symbol_library_files", lambda: {"Test": library})
    index = catalog.build_symbol_index()
    assert index["Test:Missing"]["description"] == ""
    assert index["Test:Missing"]["keywords"] == ""
    assert index["Test:Next"]["description"] == 'a "quoted" description'
    assert index["Test:Valid_1_1"]["description"] == "real top level"
    assert "Test:Missing_1_1" not in index


_KICAD_SAVED_LIBRARY = r"""(kicad_symbol_lib
	(version 20251024)
	(generator "kicad_symbol_editor")
	(symbol "First"
		(property "Reference" "U"
			(at 0 0 0)
		)
		(property "Description" "a \"quoted\" (part)"
			(at 0 0 0)
		)
		(symbol "First_1_1"
			(property "ki_keywords" "from the drawn unit"
				(at 0 0 0)
			)
		)
		(embedded_fonts no)
	)
	(symbol "Second"
		(extends "First")
		(property "ki_keywords" "second keyword"
			(at 0 0 0)
		)
	)
)
"""


def _count_full_parses(monkeypatch, catalog) -> list[str]:
    parsed: list[str] = []
    full = catalog.iter_root_children

    def counting(content: str):
        if content.startswith("(kicad_symbol_lib"):
            parsed.append(content)
        return full(content)

    monkeypatch.setattr(catalog, "iter_root_children", counting)
    return parsed


def test_library_saved_by_kicad_is_indexed_without_a_full_parse(
    tmp_path: Path, monkeypatch
) -> None:
    from kicad_mcp.library import catalog

    library = tmp_path / "saved.kicad_sym"
    library.write_text(_KICAD_SAVED_LIBRARY, encoding="utf8")
    parsed = _count_full_parses(monkeypatch, catalog)
    index = catalog.build_symbol_index({"Saved": library})
    assert parsed == []
    assert set(index) == {"Saved:First", "Saved:Second"}
    assert index["Saved:First"]["description"] == 'a "quoted" (part)'
    assert index["Saved:First"]["keywords"] == ""
    assert index["Saved:Second"]["keywords"] == "second keyword"

    monkeypatch.setattr(catalog, "_kicad_layout_headers", lambda content: None)
    assert catalog.build_symbol_index({"Saved": library}) == index
    assert len(parsed) == 1


@pytest.mark.parametrize(
    ("found", "written"),
    [
        ('\t(symbol "Second"', '\t(symbol "Hidden") (symbol "Second"'),
        ('\t(symbol "Second"', '  (symbol "Second"'),
        ("\t)\n)\n", "\t))\n"),
    ],
)
def test_library_with_any_other_layout_still_gets_a_full_parse(
    tmp_path: Path, monkeypatch, found: str, written: str
) -> None:
    from kicad_mcp.library import catalog

    assert found in _KICAD_SAVED_LIBRARY
    library = tmp_path / "edited.kicad_sym"
    library.write_text(_KICAD_SAVED_LIBRARY.replace(found, written), encoding="utf8")
    parsed = _count_full_parses(monkeypatch, catalog)
    index = catalog.build_symbol_index({"Edited": library})
    assert len(parsed) == 1
    assert {"Edited:First", "Edited:Second"} <= set(index)
    assert ("Edited:Hidden" in index) is ("Hidden" in written)


def test_symbol_index_follows_project_library_changes(tmp_path: Path, monkeypatch) -> None:
    from kicad_mcp.library import catalog

    first = tmp_path / "first.kicad_sym"
    second = tmp_path / "second.kicad_sym"
    first.write_text('(kicad_symbol_lib (symbol "First"))', encoding="utf8")
    second.write_text('(kicad_symbol_lib (symbol "Second"))', encoding="utf8")
    current = first
    monkeypatch.setattr(catalog, "_symbol_index", None)
    monkeypatch.setattr(catalog, "symbol_library_files", lambda: {"Project": current})
    assert set(catalog.get_symbol_index()) == {"Project:First"}
    current = second
    assert set(catalog.get_symbol_index()) == {"Project:Second"}
    second.write_text('(kicad_symbol_lib (symbol "EditedSymbol"))', encoding="utf8")
    assert set(catalog.get_symbol_index()) == {"Project:EditedSymbol"}
