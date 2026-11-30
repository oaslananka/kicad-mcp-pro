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
