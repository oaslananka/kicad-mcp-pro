"""Fail-closed tests for reviewed rail rule publication."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from kicad_mcp.routing.board_constraints import ReviewedRailConstraint, _rail_rule
from kicad_mcp.tools.reviewed_rail_rules import write_reviewed_rail_rules


def _rail(name: str = "+5V", layer: str = "In1.Cu") -> ReviewedRailConstraint:
    return ReviewedRailConstraint(
        net_name=name,
        layer=layer,
        copper_thickness_mm=0.035,
        max_temp_rise_c=10,
        fabrication_min_width_mm=0.15,
    )


def _board(project: Path, *, extra: str = "") -> str:
    pcb = project / "demo.kicad_pcb"
    pcb.write_text(
        '(kicad_pcb (version 20260206) (layers (0 "F.Cu" signal) '
        '(4 "In1.Cu" signal) (2 "B.Cu" signal)) '
        '(segment (net "+5V")) (segment (net "OTHER")) ' + extra + ")",
        encoding="utf-8",
    )
    return hashlib.sha256(pcb.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "existing",
    [
        '(version 1)\n(rule "pwr_5V" (constraint clearance (min 0.2mm)))\n',
        '(version 1)\n(rule "Manual width" (constraint track_width (min 0.4mm)))\n',
        '(version 1)\n(rule "reviewed rail width +5v in1.cu" (constraint clearance (min 0.2mm)))\n',
        '(version 1)\n(rule "Same" (constraint clearance (min 0.2mm)))\n'
        '(rule "same" (constraint clearance (min 0.3mm)))\n',
        '(version 1)\n(rule "Broken" (constraint clearance (min 0.2mm))\n',
        "# manual comment\n",
    ],
)
def test_conflicts_preserve_original_bytes(sample_project: Path, existing: str) -> None:
    digest = _board(sample_project)
    path = sample_project / "demo.kicad_dru"
    before = existing.encode()
    path.write_bytes(before)
    rail = _rail()
    batch = [_rail_rule(rail, 0.5)]
    with pytest.raises(ValueError):
        write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before


def test_batch_invalid_second_target_writes_nothing(sample_project: Path) -> None:
    digest = _board(sample_project)
    path = sample_project / "demo.kicad_dru"
    before = path.read_bytes()
    rails = [_rail(), _rail("OTHER", "In2.Cu")]
    batch = [_rail_rule(r, 0.5) for r in rails]
    with pytest.raises(ValueError, match="Net/layer"):
        write_reviewed_rail_rules(digest, rails, batch)
    assert path.read_bytes() == before


def test_case_collision_rejected(sample_project: Path) -> None:
    digest = _board(sample_project, extra='(segment (net "+5v")) (segment (net "Rail"))')
    # KiCad compares case-insensitively; use a genuine case-distinct net.
    pcb = sample_project / "demo.kicad_pcb"
    pcb.write_text(pcb.read_text().replace('"+5V"', '"Rail"').replace('"+5v"', '"rail"'))
    digest = hashlib.sha256(pcb.read_bytes()).hexdigest()
    path = sample_project / "demo.kicad_dru"
    before = path.read_bytes()
    rail = _rail("Rail")
    batch = [_rail_rule(rail, 0.5)]
    with pytest.raises(ValueError, match="ambiguous"):
        write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before


def test_copper_layer_table_rejects_non_copper_type(sample_project: Path) -> None:
    _board(sample_project)
    pcb = sample_project / "demo.kicad_pcb"
    pcb.write_text(pcb.read_text().replace('(4 "In1.Cu" signal)', '(4 "In1.Cu" user)'))
    digest = hashlib.sha256(pcb.read_bytes()).hexdigest()
    rail = _rail()
    path = sample_project / "demo.kicad_dru"
    before = path.read_bytes()
    batch = [_rail_rule(rail, 0.5)]
    with pytest.raises(ValueError, match="Net/layer"):
        write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before


def test_phantom_net_in_unrelated_metadata_is_not_board_net(sample_project: Path) -> None:
    digest = _board(sample_project, extra='(property "fake" (net "PHANTOM"))')
    rail = _rail("PHANTOM")
    path = sample_project / "demo.kicad_dru"
    before = path.read_bytes()
    batch = [_rail_rule(rail, 0.5)]
    with pytest.raises(ValueError, match="Net/layer"):
        write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before


def test_versioned_legacy_wrapper_is_not_appended_to(sample_project: Path) -> None:
    digest = _board(sample_project)
    path = sample_project / "demo.kicad_dru"
    before = b"(version 1)\n(rules)\n"
    path.write_bytes(before)
    rail = _rail()
    batch = [_rail_rule(rail, 0.5)]
    with pytest.raises(ValueError, match="native"):
        write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before


def test_bounded_board_read_rejects_large_input(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import reviewed_rail_rules as writer

    digest = _board(sample_project)
    path = sample_project / "demo.kicad_dru"
    before = path.read_bytes()
    monkeypatch.setattr(writer, "_MAX_BOARD_BYTES", 32, raising=False)
    rail = _rail()
    batch = [_rail_rule(rail, 0.5)]
    with pytest.raises(ValueError, match="size"):
        write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before


def test_atomic_writer_failure_preserves_existing_rules(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import reviewed_rail_rules as writer

    digest = _board(sample_project)
    path = sample_project / "demo.kicad_dru"
    before = path.read_bytes()
    rails = [_rail(), _rail("OTHER")]
    attempts = []

    def fail(target: Path, content: str) -> None:
        attempts.append((target, content))
        raise OSError("disk write failed")

    monkeypatch.setattr(writer, "atomic_metadata_write", fail)
    batch = [_rail_rule(r, 0.5) for r in rails]
    with pytest.raises(OSError, match="disk write failed"):
        write_reviewed_rail_rules(digest, rails, batch)
    assert len(attempts) == 1
    assert "Reviewed rail width +5V In1.Cu" in attempts[0][1]
    assert "Reviewed rail width OTHER In1.Cu" in attempts[0][1]
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "content, message",
    [
        (b"(other)", "Invalid saved PCB root"),
        (b"(", "Cannot parse"),
    ],
)
def test_invalid_saved_board(sample_project: Path, content: bytes, message: str) -> None:
    from kicad_mcp.tools.reviewed_rail_rules import inspect_saved_board

    (sample_project / "demo.kicad_pcb").write_bytes(content)
    with pytest.raises(ValueError, match=message):
        inspect_saved_board()


def test_missing_board_and_invalid_digest(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.config import get_config
    from kicad_mcp.tools.reviewed_rail_rules import _saved_board

    cfg = get_config()
    with pytest.raises(ValueError, match="lowercase"):
        _saved_board("not-a-hash")
    pcb = sample_project / "demo.kicad_pcb"
    pcb.unlink()
    with pytest.raises(ValueError, match="regular"):
        _saved_board()
    monkeypatch.setattr(cfg, "pcb_file", sample_project / "demo.kicad_sch")
    with pytest.raises(ValueError, match="not a .kicad_pcb"):
        _saved_board()
    monkeypatch.setattr(cfg, "pcb_file", None)
    with pytest.raises(ValueError, match="saved PCB first"):
        _saved_board()


def test_nested_and_oversized_rules_refused(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import reviewed_rail_rules as writer

    digest = _board(sample_project)
    rail = _rail()
    path = sample_project / "demo.kicad_dru"
    before = path.read_bytes()
    monkeypatch.setattr(writer, "_MAX_RULE_BYTES", 32)
    batch = [_rail_rule(rail, 0.5)]
    with pytest.raises(ValueError, match="Generated rule file exceeds"):
        write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before

    def too_deep(_content: str):
        raise RecursionError("nested rules")

    monkeypatch.setattr(writer, "parse_dru", too_deep)
    batch = [_rail_rule(rail, 0.5)]
    with pytest.raises(ValueError, match="nesting"):
        write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before


def test_board_and_rule_changes_during_planning_refused(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import reviewed_rail_rules as writer

    digest = _board(sample_project)
    rail = _rail()
    path = sample_project / "demo.kicad_dru"
    before = path.read_bytes()
    pcb, sha, nets, layers = writer._saved_board(digest)
    boards = iter([(pcb, sha, nets, layers), (pcb.with_stem("other"), sha, nets, layers)])
    with monkeypatch.context() as patch:
        patch.setattr(writer, "_saved_board", lambda *_args: next(boards))
        batch = [_rail_rule(rail, 0.5)]
        with pytest.raises(ValueError, match="Selected PCB changed"):
            write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before
    original = writer._append_reviewed_rules
    external = b"(version 1)\n# external change\n"

    def changed(content, rules):
        candidate = original(content, rules)
        path.write_bytes(external)
        return candidate

    monkeypatch.setattr(writer, "_append_reviewed_rules", changed)
    batch = [_rail_rule(rail, 0.5)]
    with pytest.raises(ValueError, match="Custom rules changed"):
        write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == external


def test_legacy_board_pad_net_supported(sample_project: Path) -> None:
    from kicad_mcp.tools.reviewed_rail_rules import inspect_saved_board

    _board(sample_project, extra='(footprint "R" (pad "1" (net 3 "PAD_NET")))')
    assert "PAD_NET" in inspect_saved_board()["net_names"]


def test_project_selection_and_redirected_rules_refused(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from kicad_mcp.tools import reviewed_rail_rules as writer

    digest = _board(sample_project)
    rail = _rail()
    path = sample_project / "demo.kicad_dru"
    before = path.read_bytes()
    cfg = writer.get_config()
    configs = iter([cfg, SimpleNamespace(project_dir=None)])
    with monkeypatch.context() as patch:
        patch.setattr(writer, "get_config", lambda: next(configs))
        batch = [_rail_rule(rail, 0.5)]
        with pytest.raises(ValueError, match="Project selection changed"):
            write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before
    original_resolve = writer.resolve_under
    other = sample_project / "other.kicad_dru"
    other.write_text("(version 1)\n", encoding="utf-8")
    other_before = other.read_bytes()

    def redirected(root: Path, target: Path) -> Path:
        if target.suffix == ".kicad_dru":
            return other
        return original_resolve(root, target)

    monkeypatch.setattr(writer, "resolve_under", redirected)
    batch = [_rail_rule(rail, 0.5)]
    with pytest.raises(ValueError, match="redirected"):
        write_reviewed_rail_rules(digest, [rail], batch)
    assert path.read_bytes() == before
    assert other.read_bytes() == other_before
