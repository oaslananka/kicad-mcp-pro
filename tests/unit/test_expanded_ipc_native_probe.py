"""Qualification cannot succeed with missing or merely truthy checks."""

from __future__ import annotations

import pytest

from scripts import kicad_expanded_ipc_native_probe as probe


@pytest.mark.parametrize("bad", [{}, {"fixture_unchanged": True}, {"error": "RuntimeError"}])
def test_incomplete_report_cannot_qualify(bad: dict) -> None:
    assert not probe._qualified({"checks": bad})


def test_every_required_check_must_be_boolean_true() -> None:
    checks = dict.fromkeys(probe.REQUIRED_CHECKS, True)
    assert probe._qualified({"checks": checks})
    for name in checks:
        assert not probe._qualified({"checks": {**checks, name: False}})
        assert not probe._qualified({"checks": {**checks, name: 1}})
        assert not probe._qualified({"checks": {k: v for k, v in checks.items() if k != name}})
    assert not probe._qualified({"checks": checks, "error": "RuntimeError"})


@pytest.mark.parametrize(
    ("returned_value", "observed_value", "expected"),
    [(16, 16, True), (15, 15, False), (16, 15, False), (15, 16, False)],
)
def test_update_matches_requires_both_returned_and_observed_values(
    returned_value: int, observed_value: int, expected: bool
) -> None:
    requested = {"id": "point-1", "position_nm": [16_000_000, 16_000_000]}
    returned = {"id": "point-1", "position_nm": [returned_value * 1_000_000] * 2}
    observed = {"id": "point-1", "position_nm": [observed_value * 1_000_000] * 2}
    assert probe._update_matches(requested, returned, observed) is expected


def test_update_matches_rejects_changed_identity_or_stale_table() -> None:
    requested = {"id": "table-1", "text": "SDK090 updated"}
    assert probe._update_matches(requested, dict(requested), dict(requested))
    assert not probe._update_matches(requested, requested, {**requested, "id": "table-2"})
    assert not probe._update_matches(requested, {**requested, "text": "SDK090"}, requested)
