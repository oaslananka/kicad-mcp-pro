from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp.models.intent import PowerRailSpec
from kicad_mcp.routing.board_constraints import (
    ReviewedRailConstraint,
    RoutingBoardConstraintsService,
)


def _intent(*names: str):
    return SimpleNamespace(
        power_rails=[PowerRailSpec(name=name, voltage_v=5, current_max_a=0.5) for name in names],
        interfaces=[],
    )


def _rail(net: str = "+5V", layer: str = "In1.Cu") -> ReviewedRailConstraint:
    return ReviewedRailConstraint(
        net_name=net,
        layer=layer,
        copper_thickness_mm=0.035,
        max_temp_rise_c=10,
        fabrication_min_width_mm=0.15,
    )


def test_reviewed_rail_batch_uses_correct_units_and_layer(tmp_path: Path) -> None:
    writes = []

    def write(digest, reviewed, rules):
        writes.append((digest, reviewed, rules))
        return tmp_path / "demo.kicad_dru", True

    service = RoutingBoardConstraintsService(lambda: _intent("+5V"), write)
    result = service.generate("a" * 64, [_rail(), _rail(layer="F.Cu")])
    assert result.ok
    assert result.changed
    assert len(writes) == 1
    rules = writes[0][2]
    assert "(min 0.3004mm)" in rules[0][1]
    assert "(min 0.1500mm)" in rules[1][1]
    assert "A.NetName == '+5V' && A.Layer == 'In1.Cu'" in rules[0][1]
    assert "not thermal or manufacturing sign-off" in result.warnings[0]


@pytest.mark.parametrize(
    "names, reviewed",
    [
        ((), []),
        (("+5V",), []),
        (("+5V",), [_rail("OTHER")]),
        (("+5V",), [_rail(), _rail()]),
        (("+5V", "+5V"), [_rail()]),
        (("V*",), [_rail("V*")]),
        (("V'X",), [_rail("V'X")]),
    ],
)
def test_invalid_intent_or_targets_never_reach_writer(names, reviewed) -> None:
    def unexpected(*_args: object):
        pytest.fail("Invalid plan must not reach writer")

    service = RoutingBoardConstraintsService(lambda: _intent(*names), unexpected)
    result = service.generate("a" * 64, reviewed)
    assert not result.ok
    assert not result.changed
    assert not result.artifacts


def test_writer_failure_and_noop_are_truthful(tmp_path: Path) -> None:
    def fail(*_args: object):
        raise OSError("write failed")

    service = RoutingBoardConstraintsService(lambda: _intent("+5V"), fail)
    result = service.generate("a" * 64, [_rail()])
    assert not result.ok
    assert not result.changed
    assert result.errors == ["write failed"]

    service = RoutingBoardConstraintsService(
        lambda: _intent("+5V"), lambda *_args: (tmp_path / "demo.kicad_dru", False)
    )
    result = service.generate("a" * 64, [_rail()])
    assert result.ok
    assert not result.changed
    assert result.state_delta.changed_files == []


@pytest.mark.parametrize("current", [0.0, -1.0, float("nan"), 200.0])
def test_invalid_or_unworkable_current_never_written(current: float) -> None:
    intent = _intent("+5V")
    intent.power_rails[0] = intent.power_rails[0].model_copy(update={"current_max_a": current})

    def unexpected(*_args: object):
        pytest.fail("Invalid current reached writer")

    result = RoutingBoardConstraintsService(lambda: intent, unexpected).generate(
        "a" * 64, [_rail()]
    )
    assert not result.ok
    assert not result.changed


def test_inspection_error_and_batch_limit(tmp_path: Path) -> None:
    def fail_inspection() -> dict[str, object]:
        raise OSError("board unavailable")

    def unexpected(*_args: object):
        pytest.fail("Invalid inputs reached writer")

    service = RoutingBoardConstraintsService(lambda: _intent("+5V"), unexpected, fail_inspection)
    result = service.generate()
    assert result.extra == {"inspection_error": "board unavailable"}
    result = service.generate("a" * 64, [_rail()] * 129)
    assert "At most 128" in result.errors[0]


def test_interface_warning_and_explicit_physical_limits(tmp_path: Path) -> None:
    intent = _intent("+5V")
    intent.interfaces = [object()]
    result = RoutingBoardConstraintsService(
        lambda: intent, lambda *_args: (tmp_path / "demo.kicad_dru", True)
    ).generate("a" * 64, [_rail()])
    assert result.ok
    assert result.extra["physical_inputs_verified"] is False
    assert any("Interface constraints" in w for w in result.warnings)
