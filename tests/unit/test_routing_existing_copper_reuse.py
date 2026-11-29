"""Reuse already-present same-net copper instead of publishing duplicate traces."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from kipy.board_types import BoardLayer, Net, Track
from kipy.geometry import Vector2

from kicad_mcp.models.pcb import PhysicalPadSelector
from kicad_mcp.pcb.pad_mapping import MappedPad
from kicad_mcp.tools import routing_manual_tracks as adapter


def _track(
    a: tuple[float, float],
    b: tuple[float, float],
    *,
    net: str = "+5V",
    width: float = 0.5,
    layer: int = BoardLayer.BL_F_Cu,
) -> Track:
    item = Track()
    item.start = Vector2.from_xy_mm(*a)
    item.end = Vector2.from_xy_mm(*b)
    item.layer = layer
    item.width = round(width * 1_000_000)
    native_net = Net()
    native_net.name = net
    item.net = native_net
    return item


def _arrange(
    monkeypatch: pytest.MonkeyPatch,
    tracks: list[Track],
) -> None:
    def mapped(ref: str, number: str, pos: tuple[float, float], identity: str) -> MappedPad:
        return MappedPad(
            pad=SimpleNamespace(
                number=number,
                id=SimpleNamespace(value=identity),
                net=SimpleNamespace(name="+5V"),
                position=Vector2.from_xy_mm(*pos),
            ),
            pad_id=identity,
            reference=ref,
        )

    board = SimpleNamespace(
        get_as_string=lambda: "(kicad_pcb fixed-test)",
        get_tracks=lambda: tracks,
    )
    monkeypatch.setattr(adapter, "get_board", lambda: board)
    monkeypatch.setattr(adapter, "board_pads", lambda _board: [])
    monkeypatch.setattr(adapter, "board_footprints", lambda _board: [])
    monkeypatch.setattr(
        adapter,
        "map_pads_to_footprints",
        lambda *_args: [
            mapped("C1", "1", (1.0, 1.0), "pad-one"),
            mapped("U2", "1", (5.0, 2.0), "pad-two"),
        ],
    )
    monkeypatch.setattr(adapter, "_validate_endpoint_layer", lambda *_args: True)
    monkeypatch.setattr(adapter, "snapshot_route_obstacles", lambda *_args, **_kwargs: ())
    monkeypatch.setattr(
        adapter,
        "plan_hv45_path",
        lambda *_args, **_kwargs: ((1.0, 1.0), (2.0, 2.0), (5.0, 2.0)),
    )


def _preview() -> dict:
    return json.loads(adapter._preview_route_between_pads("C1", "1", "U2", "1", "F_Cu", 0.5, 0.2))


def test_reuses_identical_same_net_existing_segment_without_rewriting_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _arrange(monkeypatch, [_track((2.0, 2.0), (1.0, 1.0))])
    candidate = _preview()

    assert candidate["status"] == "candidate"
    assert candidate["reusedExistingSegments"] == 1
    assert candidate["path_mm"] == [[1.0, 1.0], [2.0, 2.0], [5.0, 2.0]]
    assert len(candidate["segments"]) == 1
    assert candidate["segments"][0]["x1_mm"] == 2.0
    assert candidate["segments"][0]["x2_mm"] == 5.0


@pytest.mark.parametrize(
    ("net", "width", "layer"),
    [
        ("GND", 0.5, BoardLayer.BL_F_Cu),
        ("+5V", 0.3, BoardLayer.BL_F_Cu),
        ("+5V", 0.5, BoardLayer.BL_B_Cu),
    ],
)
def test_does_not_reuse_other_net_narrower_or_other_layer_copper(
    monkeypatch: pytest.MonkeyPatch,
    net: str,
    width: float,
    layer: int,
) -> None:
    _arrange(monkeypatch, [_track((1.0, 1.0), (2.0, 2.0), net=net, width=width, layer=layer)])
    candidate = _preview()

    assert candidate["status"] == "candidate"
    assert candidate["reusedExistingSegments"] == 0
    assert len(candidate["segments"]) == 2


def test_entirely_existing_route_is_a_read_only_noop_not_an_applied_candidate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _arrange(
        monkeypatch,
        [
            _track((1.0, 1.0), (2.0, 2.0)),
            _track((2.0, 2.0), (5.0, 2.0)),
        ],
    )
    result = _preview()

    assert result["status"] == "refused"
    assert result["candidateOnly"] is True
    assert "already" in result["reason"].lower()
    assert "candidateId" not in result


def test_preview_refuses_ambiguous_named_endpoint_before_planning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    _arrange(monkeypatch, [])
    mapped = adapter.map_pads_to_footprints([], [])
    target = mapped[1]
    duplicate = replace(
        target,
        pad_id="another-pad",
        pad=SimpleNamespace(
            number="1",
            id=SimpleNamespace(value="another-pad"),
            position=Vector2.from_xy_mm(5.7, 2.0),
            net=SimpleNamespace(name="+5V"),
        ),
    )
    monkeypatch.setattr(adapter, "map_pads_to_footprints", lambda *_: [*mapped, duplicate])
    monkeypatch.setattr(
        adapter, "plan_hv45_path", lambda *_a, **_kw: pytest.fail("Ambiguous endpoint")
    )
    result = _preview()
    assert result["status"] == "refused"
    assert "Ambiguous" in result["reason"]
    assert "U2:1" in result["reason"]
    assert "candidateId" not in result


def test_explicit_physical_pad_review_selects_requested_identity_without_apply_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    _arrange(monkeypatch, [])
    mapped = adapter.map_pads_to_footprints([], [])
    target = mapped[1]
    duplicate = replace(
        target,
        pad_id="another-pad",
        pad=SimpleNamespace(
            number="1",
            id=SimpleNamespace(value="another-pad"),
            position=Vector2.from_xy_mm(5.7, 2.0),
            net=SimpleNamespace(name="+5V"),
        ),
    )
    monkeypatch.setattr(adapter, "map_pads_to_footprints", lambda *_: [*mapped, duplicate])

    def snapshot(_board: object, _layer: str, ids: frozenset[str], **kwargs: object) -> tuple:
        assert ids == frozenset({"pad-one", "another-pad"})
        assert kwargs["routing_net"] is None
        return ()

    def plan(
        start: tuple[float, float], end: tuple[float, float], *_args: object, **_kwargs: object
    ) -> tuple:
        assert start == (1.0, 1.0)
        assert end == (5.7, 2.0)
        return (start, (2.0, 2.0), end)

    monkeypatch.setattr(adapter, "snapshot_route_obstacles", snapshot)
    monkeypatch.setattr(adapter, "plan_hv45_path", plan)
    result = json.loads(
        adapter._preview_route_between_pads(
            "C1",
            PhysicalPadSelector(number="1", uuid="pad-one"),
            "U2",
            PhysicalPadSelector(number="1", uuid="another-pad"),
        )
    )
    assert result["status"] == "review"
    assert result["endpointUuids"] == ["pad-one", "another-pad"]
    assert result["noBoardMutation"] is True
    assert result["drcVerified"] is False
    assert result["endpointConnectivityVerified"] is False
    assert "candidateId" not in result


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("pad-one", "pad-one"),
        ("pad-one", "unknown"),
        ("pad-two", "pad-one"),
        ("unknown", "pad-two"),
    ],
)
def test_explicit_physical_pad_review_refuses_invalid_or_wrong_owner_ids(
    monkeypatch: pytest.MonkeyPatch,
    first: str,
    second: str,
) -> None:
    _arrange(monkeypatch, [])
    monkeypatch.setattr(
        adapter, "plan_hv45_path", lambda *_a, **_kw: pytest.fail("Invalid endpoint")
    )
    result = json.loads(
        adapter._preview_route_between_pads(
            "C1",
            PhysicalPadSelector(number="1", uuid=first),
            "U2",
            PhysicalPadSelector(number="1", uuid=second),
        )
    )
    assert result["status"] == "refused"
    assert "candidateId" not in result


def test_explicit_review_requires_two_selectors(monkeypatch: pytest.MonkeyPatch) -> None:
    _arrange(monkeypatch, [])
    result = json.loads(
        adapter._preview_route_between_pads(
            "C1", PhysicalPadSelector(number="1", uuid="pad-one"), "U2", "1"
        )
    )
    assert result["status"] == "refused"
    assert "two physical pad selectors" in result["reason"]


def test_explicit_review_rejects_mismatched_pad_number(monkeypatch: pytest.MonkeyPatch) -> None:
    _arrange(monkeypatch, [])
    result = json.loads(
        adapter._preview_route_between_pads(
            "C1",
            PhysicalPadSelector(number="2", uuid="pad-one"),
            "U2",
            PhysicalPadSelector(number="1", uuid="pad-two"),
        )
    )
    assert result["status"] == "refused"
    assert "requested identity" in result["reason"]


@pytest.mark.parametrize("fault", ["identity", "revision", "blocked"])
def test_explicit_review_refuses_changed_or_unavailable_evidence(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    from kicad_mcp.routing.path_planner import RoutePlanningError

    _arrange(monkeypatch, [])
    mapped = adapter.map_pads_to_footprints([], [])
    if fault == "identity":
        mapped[1].pad.id.value = "different-id"
        monkeypatch.setattr(adapter, "map_pads_to_footprints", lambda *_: mapped)
    elif fault == "revision":
        board = adapter.get_board()
        revisions = iter(["(kicad_pcb fixed-test)", "(kicad_pcb changed)"])
        board.get_as_string = lambda: next(revisions)
    else:

        def blocked(*_a: object, **_kw: object) -> tuple:
            raise RoutePlanningError("Unsupported copper geometry")

        monkeypatch.setattr(adapter, "snapshot_route_obstacles", blocked)
    result = json.loads(
        adapter._preview_route_between_pads(
            "C1",
            PhysicalPadSelector(number="1", uuid="pad-one"),
            "U2",
            PhysicalPadSelector(number="1", uuid="pad-two"),
        )
    )
    assert result["status"] == "refused"
    assert "candidateId" not in result


def test_public_uuid_review_avoids_unselected_same_net_pad(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import anyio
    from kipy.board_types import BoardRectangle, Pad

    from kicad_mcp.operating_modes import OperatingMode
    from kicad_mcp.routing.path_planner import CircleObstacle, _segment_clear
    from kicad_mcp.server import build_server

    def pad(identity: str, x: float) -> Pad:
        item = Pad()
        item.id.value = identity
        item.number = "39" if identity != "source" else "2"
        item.position = Vector2.from_xy_mm(x, 10)
        item.padstack.layers = [BoardLayer.BL_F_Cu]
        item.padstack.copper_layers[0].size = Vector2.from_xy_mm(1, 1)
        net = Net()
        net.name = "GND"
        item.net = net
        return item

    source, other, target = pad("source", 5), pad("other", 10), pad("target", 15)
    outline = BoardRectangle()
    outline.layer = BoardLayer.BL_Edge_Cuts
    outline.top_left = Vector2.from_xy_mm(0, 0)
    outline.bottom_right = Vector2.from_xy_mm(20, 20)

    def footprint(ref: str, pads: list[Pad]) -> SimpleNamespace:
        return SimpleNamespace(
            reference_field=SimpleNamespace(text=SimpleNamespace(value=ref)),
            definition=SimpleNamespace(pads=pads),
        )

    board = SimpleNamespace(
        get_as_string=lambda: "(kicad_pcb fixed-test)",
        get_pads=lambda: [source, other, target],
        get_footprints=lambda: [footprint("R2", [source]), footprint("U1", [other, target])],
        get_enabled_layers=lambda: [BoardLayer.BL_F_Cu],
        get_shapes=lambda: [outline],
        get_tracks=lambda: [],
        get_vias=lambda: [],
        get_zones=lambda: [],
        create_items=lambda *_: pytest.fail("Review must not write"),
    )
    monkeypatch.setattr(adapter, "get_board", lambda: board)
    server = build_server("expert")
    server.operating_mode = OperatingMode.READONLY
    server.filter_runtime_tools = False

    async def verify() -> None:
        result = await server.call_tool(
            "route_plan_between_pads",
            {
                "ref1": "R2",
                "pad1": {"number": "2", "uuid": "source"},
                "ref2": "U1",
                "pad2": {"number": "39", "uuid": "target"},
            },
        )
        assert not result.is_error, result
        payload = json.loads(result.content[0].text)
        assert payload["status"] == "review"
        assert payload["endpointUuids"] == ["source", "target"]
        assert "candidateId" not in payload
        assert payload["path_mm"][0] == [5.0, 10.0]
        assert payload["path_mm"][-1] == [15.0, 10.0]
        assert len(payload["path_mm"]) > 2
        obstacles = (CircleObstacle(10, 10, 0.5),)
        assert all(
            _segment_clear(tuple(a), tuple(b), obstacles, 0.325)
            for a, b in zip(payload["path_mm"], payload["path_mm"][1:], strict=False)
        )

    anyio.run(verify)


def test_preview_refuses_unavailable_native_pad_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _arrange(monkeypatch, [])
    mapped = adapter.map_pads_to_footprints([], [])
    mapped[1].pad.id.value = ""
    monkeypatch.setattr(adapter, "map_pads_to_footprints", lambda *_: mapped)
    monkeypatch.setattr(
        adapter, "plan_hv45_path", lambda *_a, **_kw: pytest.fail("Missing identity")
    )
    result = _preview()
    assert result["status"] == "refused"
    assert result["reason"] == "Native pad identities unavailable"
    assert "candidateId" not in result
