from pathlib import Path

import pytest

from kicad_mcp.tools import library as library_mod


def test_component_rows_expand_reused_hierarchical_instances(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sch_file = tmp_path / "channel.kicad_sch"
    sch_file.write_text(
        '(kicad_sch (symbol (lib_id "Device:R") '
        '(property "Reference" "R201") '
        '(property "Value" "10k") '
        '(property "Footprint" "Resistor_SMD:R_0805") '
        '(property "LCSC" "C123") '
        '(instances (path "/a" (reference "R201") (unit 1)) '
        '(path "/b" (reference "R301") (unit 1)))))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {
                "symbols": [
                    {
                        "reference": "R201",
                        "value": "10k",
                        "footprint": "Resistor_SMD:R_0805",
                        "lib_id": "Device:R",
                    }
                ]
            }

    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: sch_file)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [sch_file])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()
    by_reference = {row["reference"]: row for row in rows}

    assert set(by_reference) == {"R201", "R301"}
    assert by_reference["R201"]["lcsc"] == "C123"
    assert by_reference["R301"]["lcsc"] == "C123"
    assert by_reference["R301"]["value"] == "10k"


def test_symbol_instance_references_falls_back_without_instances() -> None:
    block = '(symbol (lib_id "Device:R") (property "Reference" "R7"))'

    assert library_mod._symbol_instance_references(block, "R7") == ["R7"]


def test_component_rows_propagate_metadata_to_every_instance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sch_file = tmp_path / "channel.kicad_sch"
    sch_file.write_text(
        '(kicad_sch (symbol (lib_id "Device:R") '
        '(property "Reference" "R201") '
        '(property "Value" "10k") '
        '(property "Footprint" "Resistor_SMD:R_0805") '
        '(property "MPN" "RC0805FR-0710KL") '
        '(property "Manufacturer" "Yageo") '
        '(property "Populate" "Hand") '
        '(instances (path "/a" (reference "R201") (unit 1)) '
        '(path "/b" (reference "R301") (unit 1)))))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {
                "symbols": [
                    {
                        "reference": "R201",
                        "value": "10k",
                        "footprint": "Resistor_SMD:R_0805",
                        "lib_id": "Device:R",
                    }
                ]
            }

    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: sch_file)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [sch_file])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()

    assert {row["reference"] for row in rows} == {"R201", "R301"}
    assert {row["mpn"] for row in rows} == {"RC0805FR-0710KL"}
    assert {row["manufacturer"] for row in rows} == {"Yageo"}
    assert {row["populate"] for row in rows} == {"Hand"}


def test_component_rows_propagate_dnp_to_every_instance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sch_file = tmp_path / "channel.kicad_sch"
    sch_file.write_text(
        '(kicad_sch (symbol (lib_id "Device:R") '
        '(property "Reference" "R201") '
        '(property "Value" "10k") '
        '(property "Footprint" "Resistor_SMD:R_0805") '
        "(dnp yes) "
        '(instances (path "/a" (reference "R201") (unit 1)) '
        '(path "/b" (reference "R301") (unit 1)))))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {
                "symbols": [
                    {
                        "reference": "R201",
                        "value": "10k",
                        "footprint": "Resistor_SMD:R_0805",
                        "lib_id": "Device:R",
                    }
                ]
            }

    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: sch_file)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [sch_file])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()

    assert {row["reference"] for row in rows} == {"R201", "R301"}
    assert {row["populate"] for row in rows} == {"DNP"}


def test_component_rows_use_placed_block_properties(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sch_file = tmp_path / "channel.kicad_sch"
    sch_file.write_text(
        '(kicad_sch (symbol (lib_id "Device:R") '
        '(property "Reference" "R999") '
        '(property "Value" "10k")))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {
                "symbols": [
                    {
                        "reference": "R201",
                        "value": "10k",
                        "footprint": "",
                        "lib_id": "Device:R",
                    }
                ]
            }

    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: sch_file)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [sch_file])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()

    assert [row["reference"] for row in rows] == ["R999"]
    assert rows[0]["value"] == "10k"


def test_component_rows_skip_internal_instance_references(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sch_file = tmp_path / "channel.kicad_sch"
    sch_file.write_text(
        '(kicad_sch (symbol (lib_id "Device:R") '
        '(property "Reference" "R201") '
        '(property "Value" "10k") '
        '(instances (path "/power" (reference "#PWR01") (unit 1)) '
        '(path "/channel" (reference "R301") (unit 1)))))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {
                "symbols": [
                    {
                        "reference": "R201",
                        "value": "10k",
                        "footprint": "",
                        "lib_id": "Device:R",
                    }
                ]
            }

    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: sch_file)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [sch_file])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()

    assert {row["reference"] for row in rows} == {"R301"}
    assert all(not row["reference"].startswith("#") for row in rows)


def test_component_rows_propagate_exclude_from_bom_to_every_instance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sch_file = tmp_path / "channel.kicad_sch"
    sch_file.write_text(
        '(kicad_sch (symbol (lib_id "Device:R") '
        '(property "Reference" "R201") '
        '(property "Value" "10k") '
        '(property "Exclude from BOM" "yes") '
        '(instances (path "/a" (reference "R201") (unit 1)) '
        '(path "/b" (reference "R301") (unit 1)))))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {
                "symbols": [
                    {
                        "reference": "R201",
                        "value": "10k",
                        "footprint": "",
                        "lib_id": "Device:R",
                    }
                ]
            }

    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: sch_file)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [sch_file])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()

    assert {row["reference"] for row in rows} == {"R201", "R301"}
    assert {row["populate"] for row in rows} == {"DNP"}


def test_instance_references_ignore_foreign_projects_and_nonexistent_paths() -> None:
    block = (
        '(symbol (lib_id "Device:R") (property "Reference" "R1") '
        "(instances "
        '(project "A" (path "/root/child" (reference "R1") (unit 1))) '
        '(project "B" (path "/root/child" (reference "R101") (unit 1)) '
        '(path "/not-a-sheet" (reference "R999") (unit 1)))))'
    )
    assert library_mod._symbol_instance_references(
        block, "R1", project_name="B", valid_paths={"/root/child"}
    ) == ["R101"]


def test_bom_reused_sheet_omits_references_from_another_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config

    root = tmp_path / "B.kicad_sch"
    child = tmp_path / "channel.kicad_sch"
    root.write_text(
        '(kicad_sch (uuid "root") '
        '(sheet (at 50 50) (size 25 15) (uuid "child") (property "Sheetname" "Channel") '
        '(property "Sheetfile" "channel.kicad_sch")))',
        encoding="utf-8",
    )
    child.write_text(
        '(kicad_sch (uuid "child-file") (symbol (lib_id "Device:R") '
        '(property "Reference" "R1") (property "Value" "10k") '
        '(instances (project "A" (path "/root/child" (reference "R1") (unit 1))) '
        '(project "B" (path "/root/child" (reference "R101") (unit 1))))))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {
                "symbols": [
                    {"reference": "R1", "value": "10k", "footprint": "", "lib_id": "Device:R"}
                ]
            }

    cfg = get_config()
    cfg.project_file = tmp_path / "B.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [child])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())
    rows = library_mod._schematic_component_rows()
    assert {row["reference"] for row in rows} == {"R101"}


def test_current_project_reused_sheet_expands_every_valid_instance() -> None:
    block = (
        '(symbol (lib_id "Device:R") (property "Reference" "R201") '
        "(instances "
        '(project "B" (path "/root/channel1" (reference "R201") (unit 1)) '
        '(path "/root/channel2" (reference "R301") (unit 1))) '
        '(project "A" (path "/old/instance" (reference "R1") (unit 1)))))'
    )
    refs = library_mod._symbol_instance_references(
        block, "R201", project_name="B", valid_paths={"/root/channel1", "/root/channel2"}
    )
    assert refs == ["R201", "R301"]


def test_component_rows_traverse_subdirectory_and_reused_sheet_instances(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config

    root = tmp_path / "P.kicad_sch"
    child = tmp_path / "sch" / "channel.kicad_sch"
    child.parent.mkdir()
    root.write_text(
        '(kicad_sch (uuid "root") '
        '(sheet (at 10 10) (size 25 15) (uuid "sheet-a") '
        '(property "Sheetname" "Channel A") '
        '(property "Sheetfile" "sch/channel.kicad_sch")) '
        '(sheet (at 50 10) (size 25 15) (uuid "sheet-b") '
        '(property "Sheetname" "Channel B") '
        '(property "Sheetfile" "sch/channel.kicad_sch")))',
        encoding="utf-8",
    )
    child.write_text(
        '(kicad_sch (uuid "child") (symbol (lib_id "Device:R") '
        '(property "Reference" "R201") (property "Value" "10k") '
        '(property "Footprint" "Resistor_SMD:R_0805") (property "LCSC" "C123") '
        '(instances (project "P" '
        '(path "/root/sheet-a" (reference "R201") (unit 1)) '
        '(path "/root/sheet-b" (reference "R301") (unit 1)))))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, path: Path) -> dict[str, object]:
            if path != child:
                return {"symbols": []}
            return {
                "symbols": [
                    {
                        "reference": "R201",
                        "value": "10k",
                        "footprint": "Resistor_SMD:R_0805",
                        "lib_id": "Device:R",
                    }
                ]
            }

    cfg = get_config()
    cfg.project_file = tmp_path / "P.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [root])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()
    by_reference = {row["reference"]: row for row in rows}

    assert set(by_reference) == {"R201", "R301"}
    assert by_reference["R201"]["lcsc"] == "C123"
    assert by_reference["R301"]["lcsc"] == "C123"
    assert rows.issues == []


def test_component_rows_dedupe_multiunit_and_skip_power_and_non_bom_symbols(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config

    root = tmp_path / "P.kicad_sch"
    root.write_text(
        '(kicad_sch (uuid "root") '
        '(symbol (lib_id "Amplifier:TL072") (unit 1) (in_bom yes) (dnp no) '
        '(property "Reference" "U1") (property "Value" "TL072") '
        '(property "Footprint" "Package_SO:SOIC-8") '
        '(instances (project "P" (path "/root" (reference "U1") (unit 1))))) '
        '(symbol (lib_id "Amplifier:TL072") (unit 2) (in_bom yes) (dnp no) '
        '(property "Reference" "U1") (property "Value" "TL072") '
        '(property "Footprint" "Package_SO:SOIC-8") '
        '(instances (project "P" (path "/root" (reference "U1") (unit 2))))) '
        '(symbol (lib_id "power:GND") (unit 1) (in_bom yes) (dnp no) '
        '(property "Reference" "#PWR01") (property "Value" "GND") '
        '(instances (project "P" (path "/root" (reference "#PWR01") (unit 1))))) '
        '(symbol (lib_id "Mechanical:MountingHole") (unit 1) (in_bom no) (dnp no) '
        '(property "Reference" "H1") (property "Value" "MountingHole") '
        '(instances (project "P" (path "/root" (reference "H1") (unit 1))))))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {
                "symbols": [
                    {
                        "reference": "U1",
                        "value": "TL072",
                        "footprint": "Package_SO:SOIC-8",
                        "lib_id": "Amplifier:TL072",
                        "in_bom": True,
                    },
                    {
                        "reference": "U1",
                        "value": "TL072",
                        "footprint": "Package_SO:SOIC-8",
                        "lib_id": "Amplifier:TL072",
                        "in_bom": True,
                    },
                    {
                        "reference": "#PWR01",
                        "value": "GND",
                        "footprint": "",
                        "lib_id": "power:GND",
                        "in_bom": True,
                    },
                    {
                        "reference": "H1",
                        "value": "MountingHole",
                        "footprint": "",
                        "lib_id": "Mechanical:MountingHole",
                        "in_bom": False,
                    },
                ]
            }

    cfg = get_config()
    cfg.project_file = tmp_path / "P.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [root])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()

    assert [row["reference"] for row in rows] == ["U1"]
    assert rows[0]["value"] == "TL072"
    assert rows[0]["footprint"] == "Package_SO:SOIC-8"


def test_component_rows_report_missing_sheet_and_release_bom_is_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config
    from kicad_mcp.tools import validation

    root = tmp_path / "P.kicad_sch"
    root.write_text(
        '(kicad_sch (uuid "root") '
        '(symbol (lib_id "Device:R") (unit 1) (in_bom yes) (dnp no) '
        '(property "Reference" "R1") (property "Value" "10k") '
        '(property "Footprint" "Resistor_SMD:R_0805") '
        '(property "MPN" "RC0805") (property "LCSC" "C1") '
        '(instances (project "P" (path "/root" (reference "R1") (unit 1))))) '
        '(sheet (at 50 50) (size 25 15) (uuid "sheet-missing") '
        '(property "Sheetname" "Power") '
        '(property "Sheetfile" "missing.kicad_sch")))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {
                "symbols": [
                    {
                        "reference": "R1",
                        "value": "10k",
                        "footprint": "Resistor_SMD:R_0805",
                        "lib_id": "Device:R",
                        "in_bom": True,
                    }
                ]
            }

    cfg = get_config()
    cfg.project_file = tmp_path / "P.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [root])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()
    issues = rows.issues
    assert {row["reference"] for row in rows} == {"R1"}
    assert issues
    assert any(
        "Power" in issue and "missing.kicad_sch" in issue and "missing" in issue.lower()
        for issue in issues
    )

    payload = validation._release_bom_readiness()
    assert payload.populated_refs == 1
    assert payload.sheet_issues == issues
    assert "incomplete" in payload.summary.lower()
    assert "Power" in payload.summary or "missing.kicad_sch" in payload.summary


def test_release_bom_readiness_reports_only_dnp_without_pass_wording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config
    from kicad_mcp.tools import validation

    root = tmp_path / "P.kicad_sch"
    root.write_text(
        '(kicad_sch (uuid "root") '
        '(symbol (lib_id "Device:R") (unit 1) (in_bom yes) (dnp yes) '
        '(property "Reference" "R1") (property "Value" "10k") '
        '(property "Footprint" "Resistor_SMD:R_0805") '
        '(instances (project "P" (path "/root" (reference "R1") (unit 1))))))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {
                "symbols": [
                    {
                        "reference": "R1",
                        "value": "10k",
                        "footprint": "Resistor_SMD:R_0805",
                        "lib_id": "Device:R",
                        "in_bom": True,
                    }
                ]
            }

    cfg = get_config()
    cfg.project_file = tmp_path / "P.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [root])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    payload = validation._release_bom_readiness()

    assert payload.total_refs == 1
    assert payload.populated_refs == 0
    assert payload.dnp_refs == 1
    assert "nothing to confirm" in payload.summary.lower()
    assert "include mpn, lcsc, and footprint fields" not in payload.summary.lower()


def test_release_bom_readiness_reports_nothing_to_confirm_with_sheet_issue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config
    from kicad_mcp.tools import validation

    root = tmp_path / "P.kicad_sch"
    root.write_text(
        '(kicad_sch (uuid "root") '
        '(symbol (lib_id "Device:R") (unit 1) (in_bom yes) (dnp yes) '
        '(property "Reference" "R1") (property "Value" "10k") '
        '(property "Footprint" "Resistor_SMD:R_0805") '
        '(instances (project "P" (path "/root" (reference "R1") (unit 1))))) '
        '(sheet (at 50 50) (size 25 15) (uuid "sheet-missing") '
        '(property "Sheetname" "Power") '
        '(property "Sheetfile" "missing.kicad_sch")))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {"symbols": []}

    cfg = get_config()
    cfg.project_file = tmp_path / "P.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [root])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    payload = validation._release_bom_readiness()

    assert payload.total_refs == 1
    assert payload.populated_refs == 0
    assert payload.dnp_refs == 1
    assert payload.sheet_issues
    assert "incomplete" in payload.summary.lower()
    assert "nothing to confirm" in payload.summary.lower()
    assert "include mpn, lcsc, and footprint fields" not in payload.summary.lower()


def test_component_rows_keep_duplicate_property_reference_holders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config

    root = tmp_path / "P.kicad_sch"
    root.write_text(
        '(kicad_sch (uuid "root") '
        '(symbol (lib_id "Device:R") (unit 1) (in_bom yes) (dnp no) '
        '(property "Reference" "R2") (property "Value" "1k") '
        '(property "Footprint" "Resistor_SMD:R_0603") (property "MPN" "MPN-1K") '
        '(instances (project "P" (path "/root" (reference "R2") (unit 1))))) '
        '(symbol (lib_id "Device:R") (unit 1) (in_bom yes) (dnp no) '
        '(property "Reference" "R2") (property "Value" "10k") '
        '(property "Footprint" "Resistor_SMD:R_0805") (property "MPN" "MPN-10K") '
        '(instances (project "P" (path "/root" (reference "R5") (unit 1))))) '
        '(symbol (lib_id "Device:R") (unit 1) (in_bom yes) (dnp no) '
        '(property "Reference" "R2") (property "Value" "100k") '
        '(property "Footprint" "Resistor_SMD:R_1206") (property "MPN" "MPN-100K") '
        '(instances (project "P" (path "/root" (reference "R6") (unit 1))))))',
        encoding="utf-8",
    )

    cfg = get_config()
    cfg.project_file = tmp_path / "P.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [root])

    rows = library_mod._schematic_component_rows()
    by_reference = {row["reference"]: row for row in rows}

    assert set(by_reference) == {"R2", "R5", "R6"}
    assert (by_reference["R2"]["value"], by_reference["R2"]["footprint"]) == (
        "1k",
        "Resistor_SMD:R_0603",
    )
    assert (by_reference["R5"]["value"], by_reference["R5"]["footprint"]) == (
        "10k",
        "Resistor_SMD:R_0805",
    )
    assert (by_reference["R6"]["value"], by_reference["R6"]["footprint"]) == (
        "100k",
        "Resistor_SMD:R_1206",
    )
    assert by_reference["R2"]["mpn"] == "MPN-1K"
    assert by_reference["R5"]["mpn"] == "MPN-10K"
    assert by_reference["R6"]["mpn"] == "MPN-100K"


def test_component_rows_do_not_remove_real_part_when_non_bom_shares_property_reference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config

    root = tmp_path / "P.kicad_sch"
    root.write_text(
        '(kicad_sch (uuid "root") '
        '(symbol (lib_id "Device:R") (unit 1) (in_bom yes) (dnp no) '
        '(property "Reference" "R2") (property "Value" "10k") '
        '(property "Footprint" "Resistor_SMD:R_0805") '
        '(instances (project "P" (path "/root" (reference "R2") (unit 1))))) '
        '(symbol (lib_id "Mechanical:MountingHole") (unit 1) (in_bom no) (dnp no) '
        '(property "Reference" "R2") (property "Value" "MountingHole") '
        '(instances (project "P" (path "/root" (reference "H1") (unit 1))))) '
        '(symbol (lib_id "power:GND") (unit 1) (in_bom yes) (dnp no) '
        '(property "Reference" "R2") (property "Value" "GND") '
        '(instances (project "P" (path "/root" (reference "#PWR01") (unit 1))))))',
        encoding="utf-8",
    )

    cfg = get_config()
    cfg.project_file = tmp_path / "P.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [root])

    rows = library_mod._schematic_component_rows()

    assert [row["reference"] for row in rows] == ["R2"]
    assert rows[0]["value"] == "10k"
    assert rows[0]["footprint"] == "Resistor_SMD:R_0805"
    assert rows[0]["lib_id"] == "Device:R"


def test_component_rows_count_unlinked_sibling_without_instance_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config

    root = tmp_path / "P.kicad_sch"
    sibling = tmp_path / "flat.kicad_sch"
    root.write_text('(kicad_sch (uuid "root"))', encoding="utf-8")
    sibling.write_text(
        '(kicad_sch (uuid "flat") '
        '(symbol (lib_id "Device:R") (unit 1) (in_bom yes) (dnp no) '
        '(property "Reference" "R9") (property "Value" "4k7") '
        '(property "Footprint" "Resistor_SMD:R_0805")))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {"symbols": []}

    cfg = get_config()
    cfg.project_file = tmp_path / "P.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [root, sibling])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()

    assert [row["reference"] for row in rows] == ["R9"]
    assert rows[0]["value"] == "4k7"
    assert rows[0]["footprint"] == "Resistor_SMD:R_0805"
    assert rows.issues == []


def test_component_rows_ignore_unlinked_sibling_with_instance_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config

    root = tmp_path / "P.kicad_sch"
    sibling = tmp_path / "stale.kicad_sch"
    root.write_text('(kicad_sch (uuid "root"))', encoding="utf-8")
    sibling.write_text(
        '(kicad_sch (uuid "stale") '
        '(symbol (lib_id "Device:R") (unit 1) (in_bom yes) (dnp no) '
        '(property "Reference" "R10") (property "Value" "10k") '
        '(property "Footprint" "Resistor_SMD:R_0805") '
        '(instances (project "P" '
        '(path "/other/root" (reference "R10") (unit 1))))))',
        encoding="utf-8",
    )

    class FakeBackend:
        def parse_schematic_file(self, _path: Path) -> dict[str, object]:
            return {"symbols": []}

    cfg = get_config()
    cfg.project_file = tmp_path / "P.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [root, sibling])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()

    assert list(rows) == []
    assert rows.issues == []


def test_component_rows_report_unreadable_unlinked_sibling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config

    root = tmp_path / "P.kicad_sch"
    sibling = tmp_path / "broken.kicad_sch"
    root.write_text('(kicad_sch (uuid "root"))', encoding="utf-8")
    sibling.write_text('(kicad_sch (uuid "broken"))', encoding="utf-8")

    class FakeBackend:
        def parse_schematic_file(self, path: Path) -> dict[str, object]:
            if path == sibling:
                raise OSError("cannot read sibling")
            return {"symbols": []}

    cfg = get_config()
    cfg.project_file = tmp_path / "P.kicad_pro"
    monkeypatch.setattr(library_mod, "_active_schematic_file", lambda: root)
    monkeypatch.setattr(library_mod, "project_schematic_files", lambda: [root, sibling])
    monkeypatch.setattr(library_mod, "get_schematic_backend", lambda: FakeBackend())

    rows = library_mod._schematic_component_rows()

    assert list(rows) == []
    assert any(
        "broken.kicad_sch" in issue and "could not be read" in issue for issue in rows.issues
    )
