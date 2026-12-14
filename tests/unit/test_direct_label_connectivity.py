"""Conservative pre-merge evidence for direct global-label connections."""

from copy import deepcopy

import pytest

from kicad_mcp.tools.schematic import _has_direct_label_connections


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "missing_geometry",
        "wire",
        "power",
        "bus",
        "empty",
        "extra_label",
        "local_scope",
        "source_mismatch",
        "duplicate_reference",
        "missing_pin",
        "conflicting_names",
        "no_connect_marker",
        "empty_name",
        "no_connect_type",
        "unknown_reference",
        "singletons",
    ],
)
def test_direct_global_label_evidence_is_conservative(case: str) -> None:
    data = {
        "symbols": [{"reference": "R1"}, {"reference": "R2"}],
        "labels": [{"name": "A", "x": 1.0, "y": 2.0}, {"name": "A", "x": 3.0, "y": 4.0}],
        "power_symbols": [],
        "wires": [],
        "buses": [],
    }
    groups = {
        (1.0, 2.0): {
            "labels": {"A"},
            "pins": [{"reference": "R1", "etype": "passive"}],
            "no_connect": False,
        },
        (3.0, 4.0): {
            "labels": {"A"},
            "pins": [{"reference": "R2", "etype": "passive"}],
            "no_connect": False,
        },
    }
    content = '(global_label "A" (at 1 2 0)) (global_label "A" (at 3 4 0))'
    first = groups[(1.0, 2.0)]
    if case == "wire":
        data["wires"] = [{}]
    elif case == "power":
        data["power_symbols"] = [{}]
    elif case == "bus":
        data["buses"] = [{}]
    elif case == "empty":
        groups = {}
    elif case == "extra_label":
        data["labels"].append(deepcopy(data["labels"][0]))
    elif case == "local_scope":
        content = content.replace("global_label", "label", 1)
    elif case == "source_mismatch":
        content = content.replace("1 2 0", "1 9 0")
    elif case == "duplicate_reference":
        data["symbols"][1]["reference"] = "R1"
    elif case == "missing_pin":
        first["pins"] = []
    elif case == "conflicting_names":
        first["labels"] = {"A", "B"}
    elif case == "no_connect_marker":
        first["no_connect"] = True
    elif case == "empty_name":
        first["labels"] = {""}
    elif case == "no_connect_type":
        first["pins"][0]["etype"] = "no_connect"
    elif case == "unknown_reference":
        first["pins"][0]["reference"] = "R3"
    elif case == "singletons":
        first["labels"] = {"B"}
        data["labels"][0]["name"] = "B"
        content = content.replace('"A"', '"B"', 1)
    assert _has_direct_label_connections(data, groups, case != "missing_geometry", content) == (
        case == "valid"
    )
