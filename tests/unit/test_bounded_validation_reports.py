"""Bounded report views must preserve the verdict from the complete result."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from kicad_mcp.config import get_config, reset_config
from kicad_mcp.tools import validation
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


@pytest.mark.parametrize("kind", ["erc", "drc"])
def test_continuation_with_saved_inputs_without_native_cli(
    sample_project: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    from kicad_mcp.config import get_config
    from kicad_mcp.tools import validation

    cfg = get_config()
    cfg.apply_project(
        sample_project,
        project_file=sample_project / "demo.kicad_pro",
        pcb_file=sample_project / "demo.kicad_pcb",
        sch_file=sample_project / "demo.kicad_sch",
    )
    raw = {
        "violations": [
            {
                "type": "test",
                "description": f"finding {i}",
                "severity": "error" if i == 5 else "warning",
            }
            for i in range(6)
        ]
    }
    calls: list[str] = []

    def runner(name: str):
        calls.append(name)
        path = sample_project / "output" / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(raw), encoding="utf-8")
        return path, raw, None

    monkeypatch.setattr(validation, f"_run_{kind}_report", runner)
    cursor = ReportCursor()
    summary = validation._run_report_view(kind, cursor, False, 0, 0, None)
    token = summary.metadata["report_token"]
    assert isinstance(token, str)
    assert summary.verdict == "FAIL"
    assert summary.metadata["total_findings"] == 6
    page = validation._run_report_view(kind, cursor, False, 2, 4, token)
    assert page.verdict == summary.verdict
    assert page.metadata["next_offset"] is None
    assert page.metadata["returned_findings"] == 2
    assert len(calls) == 1
    for args in [(21, 0, None), (0, 1, None), (0, 0, token), (2, 6, token)]:
        with pytest.raises(ValueError):
            validation._run_report_view(kind, cursor, False, *args)
    project = sample_project / "demo.kicad_pro"
    original = project.read_bytes()
    project.write_bytes(original + b"\n")
    with pytest.raises(ValueError, match="different source"):
        validation._run_report_view(kind, cursor, False, 2, 0, token)
    project.write_bytes(original)
    assert validation._run_report_view(kind, cursor, False, 2, 0, token).verdict == "FAIL"
    # A fresh run invalidates the old continuation.
    validation._run_report_view(kind, cursor, False, None, 0, None)
    with pytest.raises(ValueError, match="expired"):
        validation._run_report_view(kind, cursor, False, 2, 0, token)
    assert len(calls) == 2


def test_continuation_fails_on_changed_source_during_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import validation

    raw = {"violations": []}
    path = tmp_path / "erc_report.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    source = ReportSource(path, "old")
    cursor = ReportCursor()
    token = cursor.issue(source, raw)
    assert token
    states = iter([source, ReportSource(path, "changed")])
    monkeypatch.setattr(validation, "_report_source_state", lambda _kind: next(states))
    with pytest.raises(ValueError, match="inputs changed"):
        validation._continue_report("erc", cursor, token, 1, 0)


def test_fresh_bounded_report_refuses_changed_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kicad_mcp.tools import validation

    path = tmp_path / "drc_report.json"
    raw = {"violations": []}
    states = iter([ReportSource(path, "old"), ReportSource(path, "changed")])
    monkeypatch.setattr(validation, "_report_source_state", lambda _kind: next(states))
    monkeypatch.setattr(validation, "_run_drc_report", lambda _name: (path, raw, None))
    with pytest.raises(ValueError, match="inputs changed"):
        validation._run_report_view("drc", ReportCursor(), False, 1, 0, None)


@pytest.mark.parametrize("raw", [None, [], {"sheets": "invalid"}])
def test_erc_report_shape_refusal(raw: object) -> None:
    from kicad_mcp.validation.report_view import valid_erc_report

    assert not valid_erc_report(raw)


def test_report_source_refuses_missing_project_file(sample_project: Path) -> None:
    from kicad_mcp.config import get_config
    from kicad_mcp.tools import validation

    cfg = get_config()
    cfg.apply_project(sample_project, pcb_file=sample_project / "demo.kicad_pcb")
    cfg.project_file = sample_project / "missing.kicad_pro"
    with pytest.raises(ValueError, match="Project file is unavailable"):
        validation._report_source_state("drc")


def test_report_source_refuses_redirected_report_within_project(sample_project: Path) -> None:
    from kicad_mcp.config import get_config
    from kicad_mcp.tools import validation

    cfg = get_config()
    cfg.apply_project(sample_project, pcb_file=sample_project / "demo.kicad_pcb")
    output = sample_project / "output"
    output.mkdir(exist_ok=True)
    other = output / "other.json"
    other.write_text("{}", encoding="utf-8")
    try:
        (output / "drc_report.json").symlink_to(other)
    except OSError:
        pytest.skip("Symlinks unavailable")
    with pytest.raises(ValueError, match="Redirected report path"):
        validation._report_source_state("drc")
    assert other.read_text(encoding="utf-8") == "{}"


def test_fresh_check_can_start_at_a_later_page(monkeypatch, tmp_path) -> None:
    from kicad_mcp.tools import validation

    raw = {
        "violations": [
            {"type": "test", "description": f"finding {index}", "severity": "warning"}
            for index in range(25)
        ]
    }
    path = tmp_path / "erc_report.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    monkeypatch.setattr(
        validation, "_report_source_state", lambda _kind: ReportSource(path, "fingerprint")
    )
    monkeypatch.setattr(validation, "_run_erc_report", lambda _name: (path, raw, None))
    page = validation._run_report_view("erc", ReportCursor(), False, 20, 20, None)
    assert page.metadata["returned_findings"] == 5
    assert page.metadata["next_offset"] is None
    assert [f.description for f in page.findings] == [f"finding {i}" for i in range(20, 25)]
    with pytest.raises(ValueError, match="positive detail_limit"):
        validation._run_report_view("erc", ReportCursor(), False, None, 20, None)


@pytest.fixture
def private_output(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[tuple[Path, Path]]:
    """A read-only call: the project in one folder, its temporary files in another."""
    project, private = tmp_path / "project", tmp_path / "private"
    project.mkdir()
    private.mkdir()
    monkeypatch.setenv("KICAD_MCP_PROJECT_DIR", str(project))
    monkeypatch.setenv("KICAD_MCP_WORKSPACE_ROOT", str(project))
    monkeypatch.setenv("KICAD_MCP_READ_OUTPUT_DIR", str(private))
    reset_config()
    yield project, private
    reset_config()


def test_read_only_output_stays_out_of_the_project(private_output) -> None:
    project, private = private_output
    config = get_config()
    assert config.ensure_output_dir() == private.resolve()
    assert config.ensure_output_dir("reports") == private.resolve() / "reports"
    for escape in ("../project", "reports/../../project", str(project)):
        with pytest.raises(ValueError):
            config.ensure_output_dir(escape)
    assert list(project.iterdir()) == []


def test_read_only_output_needs_an_existing_folder(private_output) -> None:
    _, private = private_output
    private.rmdir()
    with pytest.raises(FileNotFoundError):
        get_config().ensure_output_dir()


@pytest.mark.parametrize("kind", ["drc", "erc"])
def test_read_only_report_promises_no_saved_file(
    private_output, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    _, private = private_output
    entries = [
        {"type": "test", "description": f"problem {number}", "severity": "error"}
        for number in range(3)
    ]
    raw = {"violations": entries}
    monkeypatch.setattr(validation, f"_run_{kind}_report", lambda name: (private / name, raw, None))

    def run(limit: int | None, offset: int = 0):
        return validation._run_report_view(kind, ReportCursor(), True, limit, offset, None)

    full = run(None)
    first, last = run(2), run(2, 2)
    assert first.metadata["next_offset"] == 2
    assert first.metadata["report_token"] is None
    assert first.metadata["report_path_may_be_overwritten"] is False
    assert "detail_offset" in first.text
    assert last.metadata["next_offset"] is None
    assert [len(view.findings) for view in (full, first, last)] == [3, 2, 1]
    for view in (full, first, last):
        shown = view.model_dump_json()
        assert "save_report" not in shown
        assert private.name + "/" not in shown.replace("\\", "/")
        assert view.metadata["report_path"] == f"{kind}_report.json"
        assert view.verdict == "FAIL"
