"""Quality acceptance for file-backed force-directed PCB placement."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from kicad_mcp.tools import pcb, validation
from kicad_mcp.tools.validation import PlacementAnalysis
from kicad_mcp.utils.placement import PlacementNet


@pytest.fixture(autouse=True)
def _native_drc_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    # Geometry-only unit fixtures are not valid native KiCad projects.
    monkeypatch.setattr(
        pcb,
        "run_placement_drc_preflight",
        lambda *args, **kwargs: SimpleNamespace(selected_index=0, verify_sources=lambda: None),
    )


def _board_text() -> str:
    return """(kicad_pcb
  (version 20250316)
  (generator "pytest")
  (footprint "R_0603"
    (layer "F.Cu")
    (at 20 20 0)
    (property "Reference" "R1" (at 0 -2 0))
    (property "Value" "10k" (at 0 2 0))
    (fp_rect (start -1 -0.7) (end 1 0.7)
      (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))
  )
  (footprint "R_0603"
    (layer "F.Cu")
    (at 40 20 0)
    (property "Reference" "R2" (at 0 -2 0))
    (property "Value" "10k" (at 0 2 0))
    (fp_rect (start -1 -0.7) (end 1 0.7)
      (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))
  )
)
"""


def _score(score: int, failures: list[str] | None = None) -> PlacementAnalysis:
    return PlacementAnalysis(
        footprint_count=2,
        board_width_mm=60.0,
        board_height_mm=35.0,
        board_area_mm2=2100.0,
        footprint_area_mm2=2.8,
        density_pct=0.14,
        score=score,
        hard_failures=failures or [],
    )


@pytest.mark.parametrize(
    ("original_score", "new_score", "original_failures", "new_failures", "commit"),
    [
        (80, 50, [], [], False),
        (60, 70, [], ["Connector outside board"], False),
        (45, 70, [], [], True),
        (80, 80, [], [], True),
    ],
)
def test_force_directed_placement_accepts_only_nonregressing_candidates(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    original_score: int,
    new_score: int,
    original_failures: list[str],
    new_failures: list[str],
    commit: bool,
) -> None:
    board = tmp_path / "demo.kicad_pcb"
    before = _board_text()
    board.write_text(before, encoding="utf-8")
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    monkeypatch.setattr(
        pcb, "_placement_nets_from_footprints", lambda *_: [PlacementNet("SIGNAL", ["R1", "R2"])]
    )

    def place(components, _nets, _config, *, stats):
        stats.update(iterations_run=10, converged=False)
        return [replace(c, x=c.x + 10) for c in components]

    monkeypatch.setattr(pcb, "force_directed_placement", place)

    analyses = iter([_score(original_score, original_failures)])
    monkeypatch.setattr(validation, "_placement_analysis", lambda: (next(analyses), None))
    monkeypatch.setattr(
        validation,
        "_placement_analysis_from_content",
        lambda *_: next(analyses, _score(new_score, new_failures)),
        raising=False,
    )
    writes = []

    def atomic(mutator):
        writes.append(True)
        board.write_text(mutator(board.read_text(encoding="utf-8")), encoding="utf-8")
        return str(board)

    monkeypatch.setattr(pcb, "_transactional_board_write", atomic)
    message = pcb._auto_place_force_directed_board_file()

    assert bool(writes) is commit
    if commit:
        assert board.read_text(encoding="utf-8") != before
        assert "completed" in message
    else:
        assert board.read_text(encoding="utf-8") == before
        assert "rejected" in message
        assert f"{original_score}/100" in message
        assert f"{new_score}/100" in message


def test_unchanged_solver_positions_do_not_rewrite_board(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    board = tmp_path / "demo.kicad_pcb"
    original = _board_text()
    board.write_text(original, encoding="utf-8")
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    monkeypatch.setattr(
        pcb, "_placement_nets_from_footprints", lambda *_: [PlacementNet("SIGNAL", ["R1", "R2"])]
    )

    def unchanged(components, _nets, _config, *, stats):
        stats.update(iterations_run=1, converged=True)
        return components

    monkeypatch.setattr(pcb, "force_directed_placement", unchanged)
    monkeypatch.setattr(validation, "_placement_analysis_from_content", lambda *_: _score(65))
    monkeypatch.setattr(
        pcb,
        "_transactional_board_write",
        lambda *_: pytest.fail("No-op placement must not rewrite PCB"),
    )
    message = pcb._auto_place_force_directed_board_file()
    assert "skipped" in message
    assert board.read_text(encoding="utf-8") == original


def test_candidate_evaluation_failure_preserves_board(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    board = tmp_path / "demo.kicad_pcb"
    original = _board_text()
    board.write_text(original, encoding="utf-8")
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    monkeypatch.setattr(
        pcb, "_placement_nets_from_footprints", lambda *_: [PlacementNet("SIGNAL", ["R1", "R2"])]
    )
    monkeypatch.setattr(
        pcb,
        "force_directed_placement",
        lambda components, _nets, _config, *, stats: [replace(c, x=c.x + 10) for c in components],
    )
    scores = iter([_score(65), None])
    monkeypatch.setattr(validation, "_placement_analysis_from_content", lambda *_: next(scores))
    monkeypatch.setattr(
        pcb,
        "_transactional_board_write",
        lambda *_: pytest.fail("Unscorable candidate must not rewrite PCB"),
    )
    assert "rejected" in pcb._auto_place_force_directed_board_file()
    assert board.read_text(encoding="utf-8") == original


def test_candidate_aborts_if_board_changes_before_commit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    board = tmp_path / "demo.kicad_pcb"
    board.write_text(_board_text(), encoding="utf-8")
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    monkeypatch.setattr(
        pcb, "_placement_nets_from_footprints", lambda *_: [PlacementNet("SIGNAL", ["R1", "R2"])]
    )
    monkeypatch.setattr(
        pcb,
        "force_directed_placement",
        lambda components, _nets, _config, *, stats: [replace(c, x=c.x + 10) for c in components],
    )
    monkeypatch.setattr(validation, "_placement_analysis_from_content", lambda *_: _score(70))

    def simulate_external_update(mutator):
        board.write_text("updated elsewhere", encoding="utf-8")
        mutator(board.read_text(encoding="utf-8"))
        pytest.fail("Concurrent update should stop the candidate")

    monkeypatch.setattr(pcb, "_transactional_board_write", simulate_external_update)
    with pytest.raises(RuntimeError, match="changed during auto-placement"):
        pcb._auto_place_force_directed_board_file()
    assert board.read_text(encoding="utf-8") == "updated elsewhere"


def test_candidate_scoring_matches_file_backed_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kicad_mcp.tools import design_intent_state

    board = tmp_path / "demo.kicad_pcb"
    board.write_text(_board_text(), encoding="utf-8")
    monkeypatch.setattr(validation, "_get_pcb_file", lambda: board)
    monkeypatch.setattr(
        design_intent_state,
        "resolve_design_intent",
        lambda: SimpleNamespace(resolved=design_intent_state.ProjectDesignIntent()),
    )

    disk_analysis, blocked = validation._placement_analysis()
    preview_analysis = validation._placement_analysis_from_content(
        pcb._normalize_board_content(board.read_text(encoding="utf-8"))
    )
    assert blocked is None
    assert disk_analysis is not None
    assert preview_analysis is not None
    assert disk_analysis.score == preview_analysis.score
    assert disk_analysis.hard_failures == preview_analysis.hard_failures


def test_unscorable_board_preview_is_not_an_acceptable_candidate() -> None:
    assert (
        validation._placement_analysis_from_content(
            "(kicad_pcb (version 20250316) (generator pytest))"
        )
        is None
    )


@pytest.mark.parametrize("origin", [(0.0, 0.0), (60.0, 40.0), (-60.0, -40.0), (60.25, 40.75)])
@pytest.mark.parametrize("has_outline", [True, False])
def test_file_backed_placement_is_translation_invariant(
    monkeypatch: pytest.MonkeyPatch,
    sample_project: Path,
    origin: tuple[float, float],
    has_outline: bool,
) -> None:
    from kicad_mcp.tools import design_intent_state
    from tests.integration.test_placement_quality_gate import _footprint_block

    x, y = origin
    board = sample_project / "demo.kicad_pcb"
    outline = (
        f"(gr_rect (start {x} {y}) (end {x + 40} {y + 30}) "
        '(stroke (width 0.05) (type solid)) (fill no) (layer "Edge.Cuts"))'
        if has_outline
        else ""
    )
    original = (
        pcb._default_board_text().rstrip()[:-1]
        + outline
        + _footprint_block("R1", "10k", x + 10, y + 10, net_name="SIGNAL")
        + _footprint_block("R2", "10k", x + 30, y + 20, net_name="SIGNAL")
        + ")"
    )
    board.write_text(original, encoding="utf-8")
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    monkeypatch.setattr(
        design_intent_state,
        "resolve_design_intent",
        lambda: SimpleNamespace(resolved=design_intent_state.ProjectDesignIntent()),
    )
    message = pcb._auto_place_force_directed_board_file()
    assert "completed" in message, message
    saved = board.read_text(encoding="utf-8")
    assert saved != original
    footprints = pcb._parse_board_footprint_blocks(saved)
    assert set(footprints) == {"R1", "R2"}
    assert (footprints["R1"]["x_mm"], footprints["R1"]["y_mm"]) == (x + 17, y + 14)
    assert (footprints["R2"]["x_mm"], footprints["R2"]["y_mm"]) == (x + 23, y + 16)
    assert all(entry["pad_nets"] == {"1": "SIGNAL"} for entry in footprints.values())
    analysis = validation._placement_analysis_from_content(saved)
    assert analysis is not None
    assert analysis.score == 100
    assert not analysis.hard_failures


def test_dense_translated_board_keeps_feasible_candidate(
    monkeypatch: pytest.MonkeyPatch, sample_project: Path
) -> None:
    from kicad_mcp.tools import design_intent_state
    from tests.integration.test_placement_quality_gate import _footprint_block

    board = sample_project / "demo.kicad_pcb"
    blocks = []
    expected_nets = {}
    for index in range(36):
        row, col = divmod(index, 6)
        ref = f"R{index + 1}"
        net = f"ROW{row + 1}"
        expected_nets[ref] = {"1": net}
        blocks.append(
            _footprint_block(
                ref,
                "10k",
                63 + col * 5,
                45 + row * 10,
                width_mm=3,
                height_mm=2,
                net_name=net,
            )
        )
    original = (
        pcb._default_board_text().rstrip()[:-1]
        + "(gr_rect (start 60 40) (end 92 100) (stroke (width 0.05) (type solid)) "
        + '(fill no) (layer "Edge.Cuts"))'
        + "".join(blocks)
        + ")"
    )
    board.write_text(original, encoding="utf-8")
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    monkeypatch.setattr(
        design_intent_state,
        "resolve_design_intent",
        lambda: SimpleNamespace(resolved=design_intent_state.ProjectDesignIntent()),
    )
    before = validation._placement_analysis_from_content(original)
    assert before is not None
    assert before.score == 95
    assert not before.hard_failures
    message = pcb._auto_place_force_directed_board_file()
    assert "completed" in message, message
    saved = board.read_text(encoding="utf-8")
    assert saved != original
    actual = {
        ref: entry["pad_nets"] for ref, entry in pcb._parse_board_footprint_blocks(saved).items()
    }
    assert actual == expected_nets
    after = validation._placement_analysis_from_content(saved)
    assert after is not None
    assert after.score == before.score
    assert not after.hard_failures


@pytest.mark.parametrize("lock_value", ["yes", "no"])
def test_placement_respects_explicit_footprint_lock(
    monkeypatch: pytest.MonkeyPatch,
    sample_project: Path,
    lock_value: str,
) -> None:
    from kicad_mcp.tools import design_intent_state
    from tests.integration.test_placement_quality_gate import _footprint_block

    board = sample_project / "demo.kicad_pcb"
    first = _footprint_block("R1", "10k", 70, 50, net_name="SIGNAL")
    first = first.replace('(layer "F.Cu")', f'(locked {lock_value}) (layer "F.Cu")', 1)
    original = (
        pcb._default_board_text().rstrip()[:-1]
        + "(gr_rect (start 60 40) (end 100 70) (stroke (width 0.05) (type solid)) "
        + '(fill no) (layer "Edge.Cuts"))'
        + first
        + _footprint_block("R2", "10k", 90, 60, net_name="SIGNAL")
        + ")"
    )
    board.write_text(original, encoding="utf-8")
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    monkeypatch.setattr(
        design_intent_state,
        "resolve_design_intent",
        lambda: SimpleNamespace(resolved=design_intent_state.ProjectDesignIntent()),
    )
    message = pcb._auto_place_force_directed_board_file()
    assert "completed" in message, message
    entries = pcb._parse_board_footprint_blocks(board.read_text(encoding="utf-8"))
    position = (entries["R1"]["x_mm"], entries["R1"]["y_mm"])
    if lock_value == "yes":
        assert position == (70, 50)
        assert entries["R1"]["block"] == pcb._parse_board_footprint_blocks(original)["R1"]["block"]
    else:
        assert position != (70, 50)
    assert (entries["R2"]["x_mm"], entries["R2"]["y_mm"]) != (90, 60)


def test_rejected_candidate_reports_actionable_hard_failure_details() -> None:
    message = pcb._degrading_placement_message(100, [], 60, ["R1 overlaps RF keepout 'Antenna'."])
    assert message is not None
    assert "R1 overlaps RF keepout 'Antenna'." in message
    assert "Current board preserved" in message
    assert "not proof" in message


@pytest.mark.parametrize(
    "mode", ["accept", "verified_regression", "native_refusal", "late_refusal", "budget"]
)
def test_rf_keepout_rejection_uses_safe_local_batch(
    monkeypatch: pytest.MonkeyPatch, sample_project: Path, mode: str
) -> None:
    from kicad_mcp.pcb.placement_drc_preflight import PlacementDrcError
    from kicad_mcp.tools import design_intent_state
    from tests.integration.test_placement_quality_gate import _footprint_block

    board = sample_project / "demo.kicad_pcb"
    original = (
        pcb._default_board_text().rstrip()[:-1]
        + "(gr_rect (start 60 40) (end 100 70) (stroke (width 0.05) (type solid)) "
        + '(fill no) (layer "Edge.Cuts"))'
        + _footprint_block("R1", "10k", 70, 50, net_name="SIGNAL")
        + _footprint_block("R2", "10k", 90, 60, net_name="SIGNAL")
        + ")"
    )
    board.write_text(original, encoding="utf-8")
    before = board.read_bytes()
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    intent = design_intent_state.ProjectDesignIntent(
        rf_keepout_regions=[
            design_intent_state.RFKeepoutIntent(name="Antenna", x_mm=77, y_mm=54, w_mm=2, h_mm=2)
        ]
    )
    monkeypatch.setattr(
        design_intent_state,
        "resolve_design_intent",
        lambda: SimpleNamespace(resolved=intent),
    )
    initial = validation._placement_analysis_from_content(original)
    assert initial is not None
    assert not initial.hard_failures
    calls = []

    def refuse() -> None:
        raise PlacementDrcError("Native DRC evidence unavailable.")

    def preflight(*args: object, **kwargs: object) -> SimpleNamespace:
        calls.append(True)
        assert board.read_bytes() == before
        assert args[0] == pcb._normalize_board_content(original)
        final = pcb._parse_board_footprint_blocks(str(args[1]))
        first = pcb._parse_board_footprint_blocks(str(kwargs["fallback_candidate"]))
        assert final["R1"]["y_mm"] == 56
        assert first["R1"]["y_mm"] == 51
        if mode == "native_refusal":
            refuse()
        return SimpleNamespace(
            selected_index=int(mode == "verified_regression"),
            verify_sources=refuse if mode == "late_refusal" else lambda: None,
        )

    monkeypatch.setattr(pcb, "run_placement_drc_preflight", preflight)
    message = pcb._auto_place_force_directed_board_file(
        max_seconds=1.0 if mode == "budget" else 0.0
    )
    if mode not in ("accept", "verified_regression"):
        assert "rejected" in message
        assert board.read_bytes() == before
        assert len(calls) == (0 if mode == "budget" else 1)
        if mode != "budget":
            assert "Native DRC evidence unavailable" in message
        return
    assert len(calls) == 1
    assert "completed" in message
    assert "global candidate rejected" in message
    assert board.read_bytes() != before
    saved = board.read_text(encoding="utf-8")
    analysis = validation._placement_analysis_from_content(saved)
    assert analysis is not None
    assert analysis.score >= initial.score
    assert not analysis.hard_failures
    entries = pcb._parse_board_footprint_blocks(saved)
    assert (entries["R1"]["x_mm"], entries["R1"]["y_mm"]) == (
        70,
        51 if mode == "verified_regression" else 56,
    )
    assert ("first move" in message) is (mode == "verified_regression")
    assert (entries["R2"]["x_mm"], entries["R2"]["y_mm"]) == (90, 60)


@pytest.mark.parametrize("late", [False, True])
def test_native_drc_refusal_preserves_existing_placement(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, late: bool
) -> None:
    from kicad_mcp.pcb.placement_drc_preflight import PlacementDrcError

    board = tmp_path / "demo.kicad_pcb"
    before = _board_text().encode("utf-8")
    board.write_bytes(before)
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    monkeypatch.setattr(
        pcb, "_placement_nets_from_footprints", lambda *_: [PlacementNet("SIGNAL", ["R1", "R2"])]
    )
    monkeypatch.setattr(
        pcb,
        "force_directed_placement",
        lambda components, _nets, _config, *, stats: [replace(c, x=c.x + 10) for c in components],
    )
    monkeypatch.setattr(validation, "_placement_analysis_from_content", lambda *_: _score(70))

    def refuse() -> None:
        raise PlacementDrcError("Native DRC evidence unavailable.")

    def preflight(*args: object, **kwargs: object) -> SimpleNamespace:
        if not late:
            refuse()
        return SimpleNamespace(selected_index=0, verify_sources=refuse)

    monkeypatch.setattr(pcb, "run_placement_drc_preflight", preflight)

    def atomic(mutator):
        assert late
        board.write_text(mutator(board.read_text(encoding="utf-8")), encoding="utf-8")
        pytest.fail("Refused candidate must not reach a write")

    monkeypatch.setattr(pcb, "_transactional_board_write", atomic)
    message = pcb._auto_place_force_directed_board_file()
    assert "rejected" in message
    assert "Native DRC evidence unavailable" in message
    assert board.read_bytes() == before


@pytest.mark.parametrize("selection", [0, 1, 2, None])
def test_courtyard_preview_commits_only_native_selected_candidate(
    monkeypatch: pytest.MonkeyPatch,
    sample_project: Path,
    selection: int | None,
) -> None:
    from kicad_mcp.pcb.placement_drc_preflight import PlacementDrcError
    from kicad_mcp.tools import design_intent_state
    from tests.integration.test_placement_quality_gate import _footprint_block

    board = sample_project / "demo.kicad_pcb"
    anchor = _footprint_block("R1", "10k", 70, 50, net_name="SIGNAL")
    anchor = anchor.replace('(layer "F.Cu")', '(locked yes) (layer "F.Cu")', 1)
    original = (
        pcb._default_board_text().rstrip()[:-1]
        + '(gr_rect (start 60 40) (end 100 70) (layer "Edge.Cuts"))'
        + anchor
        + _footprint_block("R2", "10k", 90, 60, net_name="SIGNAL")
        + ")"
    )
    board.write_text(original, encoding="utf-8")
    before = board.read_bytes()
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    monkeypatch.setattr(
        design_intent_state,
        "resolve_design_intent",
        lambda: SimpleNamespace(resolved=design_intent_state.ProjectDesignIntent()),
    )
    monkeypatch.setattr(
        pcb,
        "force_directed_placement",
        lambda components, _nets, _config, *, stats: [replace(c, x=10, y=10) for c in components],
    )
    candidates: list[tuple[float, float]] = []

    def preflight(*args: object, **kwargs: object) -> SimpleNamespace:
        assert board.read_bytes() == before
        assert args[0] == original
        for content in (args[1], kwargs["fallback_candidate"], kwargs["final_fallback_candidate"]):
            entries = pcb._parse_board_footprint_blocks(str(content))
            assert (
                entries["R1"]["block"] == pcb._parse_board_footprint_blocks(original)["R1"]["block"]
            )
            candidates.append((entries["R2"]["x_mm"], entries["R2"]["y_mm"]))
        assert candidates == [(70, 46), (84, 60), (89, 60)]
        if selection is None:
            raise PlacementDrcError("Native evidence unavailable.")
        return SimpleNamespace(selected_index=selection, verify_sources=lambda: None)

    monkeypatch.setattr(pcb, "run_placement_drc_preflight", preflight)
    message = pcb._auto_place_force_directed_board_file()
    if selection is None:
        assert "rejected" in message
        assert board.read_bytes() == before
        return
    assert "completed" in message
    assert ("courtyard-guided placement accepted" in message) is (selection == 0)
    assert ("first move accepted" in message) is (selection == 2)
    entries = pcb._parse_board_footprint_blocks(board.read_text(encoding="utf-8"))
    actual_position = (entries["R2"]["x_mm"], entries["R2"]["y_mm"])
    expected_position = candidates[selection]
    assert actual_position == expected_position
    assert entries["R1"]["block"] == pcb._parse_board_footprint_blocks(original)["R1"]["block"]


@pytest.mark.parametrize(("destination", "accepted"), [(90, False), (82, True), (81, True)])
def test_existing_decoupling_warning_cannot_worsen_during_placement(
    monkeypatch: pytest.MonkeyPatch,
    sample_project: Path,
    destination: int,
    accepted: bool,
) -> None:
    from kicad_mcp.tools import design_intent_state
    from tests.integration.test_placement_quality_gate import _footprint_block

    board = sample_project / "demo.kicad_pcb"
    anchor = _footprint_block("U1", "MCU", 70, 50, net_name="3V3")
    anchor = anchor.replace('(layer "F.Cu")', '(locked yes) (layer "F.Cu")', 1)
    original = (
        pcb._default_board_text().rstrip()[:-1]
        + '(gr_rect (start 60 40) (end 100 70) (layer "Edge.Cuts"))'
        + anchor
        + _footprint_block("C1", "100n", 83, 50, net_name="3V3")
        + ")"
    )
    board.write_text(original, encoding="utf-8")
    before = board.read_bytes()
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    intent = design_intent_state.ProjectDesignIntent(
        decoupling_pairs=[{"ic_ref": "U1", "cap_refs": ["C1"], "max_distance_mm": 3}]
    )
    monkeypatch.setattr(
        design_intent_state,
        "resolve_design_intent",
        lambda: SimpleNamespace(resolved=intent),
    )
    # Explicit solver budget disables the fallback; isolate global acceptance.
    monkeypatch.setattr(
        pcb,
        "force_directed_placement",
        lambda components, _nets, _config, *, stats: [
            c if c.fixed else replace(c, x=destination - 60) for c in components
        ],
    )
    message = pcb._auto_place_force_directed_board_file(max_seconds=1)
    if not accepted:
        assert "decoupling" in message.lower()
        assert "rejected" in message
        assert board.read_bytes() == before
    else:
        assert "completed" in message, message
        entries = pcb._parse_board_footprint_blocks(board.read_text(encoding="utf-8"))
        assert entries["C1"]["x_mm"] == destination


@pytest.mark.parametrize(
    ("old", "new", "regression"),
    [
        (2.0, 3.0, False),
        (2.0, 3.01, True),
        (5.0, 5.0, False),
        (5.0, 4.0, False),
        (5.0, 5.01, True),
        (5.0, None, True),
        (None, None, False),
        (5.0, float("nan"), True),
    ],
)
def test_decoupling_guard_uses_measured_limit_excess(
    old: float | None,
    new: float | None,
    regression: bool,
) -> None:
    before = _score(90)
    after = _score(90)
    key = ("U1", ("C1",), 3.0)
    if old is not None:
        before.decoupling_pad_distances[key] = old
    if new is not None:
        after.decoupling_pad_distances[key] = new
    assert bool(pcb._decoupling_regressions(before, after)) is regression


def test_local_hpwl_gain_cannot_override_decoupling_intent(
    monkeypatch: pytest.MonkeyPatch,
    sample_project: Path,
) -> None:
    from kicad_mcp.tools import design_intent_state
    from tests.integration.test_placement_quality_gate import _footprint_block

    board = sample_project / "demo.kicad_pcb"
    u1 = _footprint_block("U1", "MCU", 70, 50, net_name="3V3")
    r1 = _footprint_block("R1", "test", 96, 50, net_name="USB_D_P")
    anchors = "".join(
        block.replace('(layer "F.Cu")', '(locked yes) (layer "F.Cu")', 1) for block in (u1, r1)
    )
    cap = _footprint_block("C1", "100n", 83, 50, net_name="3V3")
    cap = cap.rstrip()[:-1] + (
        '(pad "2" smd rect (at 1 0) (size 1 1) (layers "F.Cu" "F.Mask" "F.Paste") '
        '(net 2 "USB_D_P")))'
    )
    original = (
        pcb._default_board_text().rstrip()[:-1]
        + '(gr_rect (start 60 40) (end 100 70) (layer "Edge.Cuts"))'
        + anchors
        + cap
        + ")"
    )
    board.write_text(original, encoding="utf-8")
    before = board.read_bytes()
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    intent = design_intent_state.ProjectDesignIntent(
        decoupling_pairs=[{"ic_ref": "U1", "cap_refs": ["C1"], "max_distance_mm": 3}]
    )
    monkeypatch.setattr(
        design_intent_state,
        "resolve_design_intent",
        lambda: SimpleNamespace(resolved=intent),
    )
    initial = validation._placement_analysis_from_content(original)
    assert initial is not None
    assert not initial.hard_failures
    assert initial.decoupling_pad_distances[("U1", ("C1",), 3.0)] == pytest.approx(13.0)
    # Overlapping global target; the local HPWL optimum moves C1 toward R1,
    # away from its declared supply pad. Neither candidate should be saved.
    monkeypatch.setattr(
        pcb,
        "force_directed_placement",
        lambda components, _nets, _config, *, stats: [
            c if c.fixed else replace(c, x=10, y=10) for c in components
        ],
    )
    monkeypatch.setattr(
        pcb,
        "run_placement_drc_preflight",
        lambda *args, **kwargs: pytest.fail("Regressing preview must not reach native DRC"),
    )
    message = pcb._auto_place_force_directed_board_file()
    assert "rejected" in message, message
    assert board.read_bytes() == before


@pytest.mark.parametrize(
    "mode", ["accept", "native-refused", "connectivity-refused", "budget", "missing-intent"]
)
def test_outside_board_repair_requires_complete_qualified_candidate(
    monkeypatch: pytest.MonkeyPatch,
    sample_project: Path,
    mode: str,
) -> None:
    from kicad_mcp.pcb.placement_drc_preflight import (
        PlacementConnectivityRegressionError,
        PlacementDrcError,
    )
    from kicad_mcp.tools import design_intent_state
    from tests.integration.test_placement_quality_gate import _footprint_block

    board = sample_project / "demo.kicad_pcb"
    anchor = _footprint_block("R1", "10k", 70, 50, net_name="SIGNAL")
    anchor = anchor.replace('(layer "F.Cu")', '(locked yes) (layer "F.Cu")', 1)
    original = (
        pcb._default_board_text().rstrip()[:-1]
        + '(gr_rect (start 60 40) (end 100 70) (layer "Edge.Cuts"))'
        + anchor
        + _footprint_block("R2", "10k", 105, 60, net_name="SIGNAL")
        + ")"
    )
    board.write_bytes(original.encode("utf-8"))
    before = board.read_bytes()
    monkeypatch.setattr(pcb, "_get_pcb_file_for_sync", lambda: board)
    intent = design_intent_state.ProjectDesignIntent(
        connector_refs=["J404"] if mode == "missing-intent" else []
    )
    monkeypatch.setattr(
        design_intent_state,
        "resolve_design_intent",
        lambda: SimpleNamespace(resolved=intent),
    )
    initial = validation._placement_analysis_from_content(original)
    assert initial is not None
    assert "Outside-board refs: R2" in initial.hard_failures
    monkeypatch.setattr(
        pcb,
        "force_directed_placement",
        lambda components, _nets, _config, *, stats: [
            c if c.fixed else replace(c, x=10, y=10) for c in components
        ],
    )
    previews: list[str] = []

    def preflight(*args: object, **kwargs: object) -> SimpleNamespace:
        assert board.read_bytes() == before
        assert args[0] == original
        assert kwargs["fallback_candidate"] is None
        assert kwargs["final_fallback_candidate"] is None
        content = str(args[1])
        previews.append(content)
        report = validation._placement_analysis_from_content(content)
        assert report is not None
        assert not report.hard_failures
        if mode == "native-refused":
            raise PlacementDrcError("Native evidence unavailable.")
        if mode == "connectivity-refused":
            raise PlacementConnectivityRegressionError(
                "Native DRC found additional unconnected items."
            )
        return SimpleNamespace(selected_index=0, verify_sources=lambda: None)

    monkeypatch.setattr(pcb, "run_placement_drc_preflight", preflight)
    message = pcb._auto_place_force_directed_board_file(max_seconds=1 if mode == "budget" else 0)
    assert len(previews) == (
        1 if mode in ("accept", "native-refused", "connectivity-refused") else 0
    )
    if mode == "accept":
        assert "courtyard-guided placement accepted" in message
        entries = pcb._parse_board_footprint_blocks(board.read_text(encoding="utf-8"))
        position = (entries["R2"]["x_mm"], entries["R2"]["y_mm"])
        assert position == (70, 46)
        assert entries["R1"]["block"] == pcb._parse_board_footprint_blocks(original)["R1"]["block"]
    else:
        assert "rejected" in message
        assert board.read_bytes() == before
    if mode == "connectivity-refused":
        assert "Review only: rejected placement" in message
        assert "Do not apply" in message
        assert "absolute board mm" in message
        preview = json.loads(message.split("Proposed moves (JSON):\n", 1)[1])
        assert preview == [{"ref": "R2", "from_mm": [105.0, 60.0], "to_mm": [70.0, 46.0]}]
    else:
        assert "Proposed moves (JSON)" not in message


@pytest.mark.parametrize("alternatives", [False, True])
def test_connectivity_review_requires_one_candidate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, alternatives: bool
) -> None:
    from kicad_mcp.pcb.placement_drc_preflight import PlacementConnectivityRegressionError
    from tests.integration.test_placement_quality_gate import _footprint_block

    board = tmp_path / "demo.kicad_pcb"
    outline = '(gr_rect (start 0 0) (end 100 70) (layer "Edge.Cuts"))'
    anchor = _footprint_block("R1", "10k", 20, 20, net_name="GND")
    baseline = (
        pcb._default_board_text().rstrip()[:-1]
        + outline
        + anchor
        + _footprint_block("R2", "10k", 40, 40, net_name="GND")
        + ")"
    )
    original = pcb._parse_board_footprint_blocks(baseline)["R2"]["block"]
    moved = pcb._replace_root_at(original, x_mm=30, y_mm=30, rotation=0)
    candidate = pcb._replace_board_blocks(baseline, {"R2": moved}, [])
    assert candidate != baseline
    board.write_bytes(baseline.encode("utf-8"))

    def refuse(*args: object, **kwargs: object) -> None:
        raise PlacementConnectivityRegressionError("Native DRC found additional unconnected items.")

    monkeypatch.setattr(pcb, "run_placement_drc_preflight", refuse)
    monkeypatch.setattr(pcb, "_transactional_board_write", lambda *_: pytest.fail("No write"))
    refusal, _ = pcb._commit_placement_candidate(
        board, baseline, candidate, fallback_candidate=baseline if alternatives else None
    )
    assert refusal is not None
    assert ("Proposed moves (JSON)" in refusal) is not alternatives
    assert board.read_bytes() == baseline.encode("utf-8")


@pytest.mark.parametrize(
    "case",
    [
        "no-outline",
        "changed-frame",
        "missing-ref",
        "one-footprint",
        "locked",
        "rotated",
        "long-ref",
        "unchanged",
        "routed",
        "over-limit",
    ],
)
def test_rejected_placement_review_refuses_unqualified_snapshot(case: str) -> None:
    from tests.integration.test_placement_quality_gate import _footprint_block

    outline = '(gr_rect (start 0 0) (end 100 70) (layer "Edge.Cuts"))'
    ref = "R" * 81 if case == "long-ref" else "R2"
    anchor = _footprint_block("R1", "10k", 20, 20, net_name="GND")
    other = _footprint_block(ref, "10k", 40, 40, net_name="GND")
    if case == "locked":
        other = other.replace('(layer "F.Cu")', '(locked yes) (layer "F.Cu")', 1)
    if case == "one-footprint":
        anchor = ""
    if case == "over-limit":
        anchor += "".join(
            _footprint_block(f"R{i}", "10k", 20, 20, net_name="GND") for i in range(3, 66)
        )
    if case == "no-outline":
        outline = ""
    baseline = pcb._default_board_text().rstrip()[:-1] + outline + anchor + other + ")"
    original = pcb._parse_board_footprint_blocks(baseline)[ref]["block"]
    moved = pcb._replace_root_at(
        original, x_mm=30, y_mm=30, rotation=90 if case == "rotated" else 0
    )
    candidate = pcb._replace_board_blocks(baseline, {ref: moved}, [])
    if case == "missing-ref":
        candidate = pcb._replace_board_blocks(
            baseline, {ref: moved.replace(f'"{ref}"', '"R99"', 1)}, []
        )
    elif case == "changed-frame":
        candidate = candidate.replace("(end 100 70)", "(end 110 70)", 1)
    elif case == "unchanged":
        candidate = baseline
    elif case == "routed":
        candidate = (
            candidate.rstrip()[:-1]
            + '(segment (start 20 20) (end 30 30) (width 0.25) (layer "F.Cu") (net 1)))'
        )
    assert pcb._rejected_placement_review(baseline, candidate) == ""
