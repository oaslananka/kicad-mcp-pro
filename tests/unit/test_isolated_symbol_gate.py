"""Mechanical and deliberately unconnected parts must not block the PCB sync gate."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from kicad_mcp.tools import validation
from kicad_mcp.tools.validation import _check_symbol_connectivity_and_contracts
from kicad_mcp.validation.gates import GateOutcome


def _group(ref: str, pin: str = "1", *, no_connect: bool, etype: str = "passive") -> dict[str, Any]:
    return {
        "pins": [{"reference": ref, "pin": pin, "etype": etype}],
        "names": [],
        "points": [(0.0, 0.0)],
        "no_connect": no_connect,
    }


def _isolated(groups: list[dict[str, Any]], lib_id: str = "Demo:HOLE") -> tuple[int, list[str]]:
    symbol = {"reference": "H1", "lib_id": lib_id, "footprint": "MountingHole:MountingHole_3.2mm"}
    failures: list[str] = []
    result = _check_symbol_connectivity_and_contracts("Top level", [symbol], groups, failures)
    return result[1], failures


def test_part_with_every_pin_marked_no_connect_is_not_isolated() -> None:
    assert _isolated([_group("H1", no_connect=True)]) == (0, [])
    assert _isolated([_group("H1", no_connect=False, etype="no_connect")]) == (0, [])


def test_part_with_an_unmarked_loose_pin_is_still_isolated() -> None:
    count, failures = _isolated(
        [_group("H1", "1", no_connect=True), _group("H1", "2", no_connect=False)]
    )
    assert count == 1
    assert "no meaningful" in failures[0]


@pytest.mark.parametrize(("pinless", "expected"), [(True, 0), (False, 1)])
def test_only_a_symbol_known_to_have_no_pins_is_mechanical(
    monkeypatch: pytest.MonkeyPatch, pinless: bool, expected: int
) -> None:
    monkeypatch.setattr("kicad_mcp.tools.schematic.symbol_has_no_pins", lambda _lib_id: pinless)
    assert _isolated([])[0] == expected


def test_pre_sync_report_shows_the_reason_before_the_counters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    details = [f"Counter {index}: 0" for index in range(9)] + ["FAIL: R9 is not connected."]
    monkeypatch.setattr(
        validation,
        "_evaluate_schematic_gate",
        lambda: GateOutcome(name="Schematic", status="PASS", summary="ok", details=[]),
    )
    monkeypatch.setattr(
        validation,
        "_evaluate_schematic_connectivity_gate",
        lambda: GateOutcome(name="Connectivity", status="FAIL", summary="no", details=details),
    )
    assert "FAIL: R9 is not connected." in validation._evaluate_pre_sync_gate().details


@pytest.mark.parametrize(
    ("severities", "pre_sync"),
    [(["warning", "warning"], "PASS"), (["warning", "error"], "FAIL"), ([None], "FAIL")],
)
def test_only_erc_errors_block_the_pre_sync_gate(
    monkeypatch: pytest.MonkeyPatch, severities: list[str | None], pre_sync: str
) -> None:
    violations = [
        {"type": "footprint_link_issues", **({"severity": severity} if severity else {})}
        for severity in severities
    ]
    report = {"sheets": [{"path": "/", "violations": violations}]}
    monkeypatch.setattr(validation, "_run_erc_report", lambda _name: ("", report, None))
    monkeypatch.setattr(
        validation,
        "_evaluate_schematic_connectivity_gate",
        lambda: GateOutcome(name="Connectivity", status="PASS", summary="ok"),
    )
    monkeypatch.setattr(
        validation, "get_config", lambda: SimpleNamespace(sch_file=None), raising=True
    )
    assert validation._evaluate_schematic_gate().status == "FAIL"
    assert validation._evaluate_pre_sync_gate().status == pre_sync
