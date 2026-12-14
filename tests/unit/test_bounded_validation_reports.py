"""Bounded report views must preserve the verdict from the complete result."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from kicad_mcp.tools.validation import _drc_report_payload, _erc_report_payload
from kicad_mcp.validation.report_view import ReportCursor, ReportSource, bounded_report_view


@pytest.mark.parametrize("kind", ["drc", "erc"])
@pytest.mark.parametrize("limit", [0, 1, 20])
def test_bounded_details_keep_late_error(kind: str, limit: int) -> None:
    entries = [
        {"type": "test", "description": "warning " + "x" * 4000, "severity": "warning"}
        for _ in range(25)
    ] + [{"type": "test", "description": "late error", "severity": "error"}]
    raw = {"violations": entries}
    path = Path("report.json")
    build = _drc_report_payload if kind == "drc" else _erc_report_payload
    full = build(path, raw, None, save_report=True)
    view = bounded_report_view(full, raw, limit)
    assert view.verdict == full.verdict == "FAIL"
    assert view.severity == full.severity
    assert view.failure_mode == full.failure_mode
    assert view.metadata["total_findings"] == 26
    assert view.metadata["returned_findings"] == limit
    assert view.metadata["omitted_findings"] == 26 - limit
    assert view.metadata["finding_severity_counts"] == {"warning": 25, "error": 1}
    assert len(view.findings) == limit
    assert not any(f.evidence for f in view.findings)
    assert len(view.model_dump_json()) < len(full.model_dump_json()) / 5
    expected = hashlib.sha256(
        json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert view.metadata["report_content_sha256"] == expected
    assert full.evidence[0]["violations"] == raw
    assert len(full.findings) == 26


def test_bounded_exclusions_and_incomplete_evidence() -> None:
    raw = {
        "kicad_version": "10.0.8",
        "violations": [
            {"type": "test", "description": "ignored", "severity": "error", "excluded": True},
            {"type": "test", "description": "warning", "severity": "warning"},
        ],
        "unconnected_items": [],
    }
    full = _drc_report_payload(Path("report.json"), raw, None, save_report=True)
    view = bounded_report_view(full, raw, 0)
    assert view.verdict == full.verdict == "WARN"
    assert view.metadata["excluded_violations"] == 1
    assert view.metadata["total_findings"] == 1
    assert view.metadata["completeness_problems"] == full.metadata["completeness_problems"]


@pytest.mark.parametrize("build", [_drc_report_payload, _erc_report_payload])
def test_unavailable_not_represented_as_saved_report(build) -> None:
    full = build(Path("missing.json"), None, "missing", save_report=True)
    assert bounded_report_view(full, None, 0) == full
    assert full.verdict == "FAIL"


def test_empty_report_and_invalid_limit() -> None:
    raw = {"violations": []}
    full = _drc_report_payload(Path("report.json"), raw, None, save_report=True)
    view = bounded_report_view(full, raw, 0)
    assert view.verdict == "PASS"
    assert view.metadata["total_findings"] == 0
    assert view.metadata["omitted_findings"] == 0
    with pytest.raises(ValueError):
        bounded_report_view(full, raw, 21)


@pytest.mark.parametrize(
    "raw",
    [
        {},
        {"violations": None},
        {"violations": ["not an object"]},
        {"sheets": []},
        {"sheets": [{"path": "/"}]},
        {"sheets": [{"path": "/", "violations": ["not an object"]}]},
        {"violations": [{"items": ["not an object"]}]},
        {"violations": [], "list_complete": False},
    ],
)
def test_malformed_erc_report_cannot_be_clean(raw: dict[str, object]) -> None:
    full = _erc_report_payload(Path("report.json"), raw, None, save_report=True)
    view = bounded_report_view(full, raw, 0)
    assert view.verdict == "FAIL"
    assert view.metadata["available"] is False
    assert "report_content_sha256" not in view.metadata


def test_drc_explicit_incomplete_report_keeps_failure_even_without_details() -> None:
    raw = {"violations": [], "list_complete": False}
    full = _drc_report_payload(Path("report.json"), raw, None, save_report=True)
    view = bounded_report_view(full, raw, 0)
    assert view.verdict == "FAIL"
    assert view.metadata["report_status"] == "incomplete"
    assert view.metadata["total_findings"] == 1
    assert view.metadata["returned_findings"] == 0
    assert view.metadata["completeness_problems"]


def test_cursor_requires_issued_identity_and_safe_report(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    raw = {"violations": []}
    path.write_text(json.dumps(raw), encoding="utf-8")
    source = ReportSource(path, "source-state")
    cursor = ReportCursor()
    with pytest.raises(ValueError, match="expired"):
        cursor.read(source, "unissued")
    token = cursor.issue(source, raw)
    assert token is not None
    assert cursor.read(source, token) == raw
    with pytest.raises(ValueError, match="different source"):
        cursor.read(ReportSource(path, "changed"), token)
    other = tmp_path / "other.json"
    other.write_bytes(path.read_bytes())
    with pytest.raises(ValueError, match="different source"):
        cursor.read(ReportSource(other, source.fingerprint), token)
    path.write_text("invalid JSON", encoding="utf-8")
    with pytest.raises(ValueError, match="unavailable or invalid"):
        cursor.read(source, token)
    path.unlink()
    with pytest.raises(ValueError, match="unavailable or invalid"):
        cursor.read(source, token)
    path.write_text(json.dumps({"violations": [], "changed": True}), encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        cursor.read(source, token)
    cursor.clear()
    with pytest.raises(ValueError, match="expired"):
        cursor.read(source, token)


def test_cursor_refuses_redirected_report(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    other = tmp_path / "other.json"
    other.write_text('{"violations":[]}', encoding="utf-8")
    source = ReportSource(path, "state")
    cursor = ReportCursor()
    path.write_bytes(other.read_bytes())
    token = cursor.issue(source, {"violations": []})
    assert token is not None
    path.unlink()
    try:
        path.symlink_to(other)
    except OSError:
        pytest.skip("Symlinks unavailable")
    with pytest.raises(ValueError, match="redirected or non-regular"):
        cursor.read(source, token)
    assert other.read_text(encoding="utf-8") == '{"violations":[]}'


def test_cursor_rejects_oversize_and_clears_previous_ticket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.validation import report_view

    path = tmp_path / "report.json"
    raw = {"violations": []}
    path.write_text(json.dumps(raw), encoding="utf-8")
    source = ReportSource(path, "state")
    cursor = ReportCursor()
    token = cursor.issue(source, raw)
    assert token is not None
    monkeypatch.setattr(report_view, "_MAX_REPORT_BYTES", 5)
    with pytest.raises(ValueError, match="size limit"):
        cursor.read(source, token)
    assert cursor.issue(source, raw) is None
    with pytest.raises(ValueError, match="expired"):
        cursor.read(source, token)
    path.unlink()
    assert cursor.issue(source, raw) is None
