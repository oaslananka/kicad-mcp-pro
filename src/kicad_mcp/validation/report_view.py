"""Opt-in compact views of complete validation verdicts, never new verdicts."""

from __future__ import annotations

import hashlib
import json
import secrets
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from ..export.output_safety import require_safe_export_file
from ..models.verdict import Finding, VerdictReport

MAX_DETAIL_FINDINGS = 20
_MAX_REPORT_BYTES = 32 * 1024 * 1024


def content_sha256(raw: object) -> str:
    """Digest the canonical parsed JSON, rather than the native file bytes."""
    return hashlib.sha256(
        json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class ReportSource:
    path: Path
    fingerprint: str


@dataclass(frozen=True, slots=True)
class _ReportTicket:
    token: str
    source: ReportSource
    digest: str


class ReportCursor:
    """One current ticket per tool registration, without retaining native reports."""

    def __init__(self) -> None:
        self._ticket: _ReportTicket | None = None

    def clear(self) -> None:
        self._ticket = None

    def issue(self, source: ReportSource, raw: dict[str, object]) -> str | None:
        self.clear()
        require_safe_export_file(source.path)
        try:
            if source.path.stat().st_size > _MAX_REPORT_BYTES:
                return None
        except OSError:
            return None
        token = secrets.token_hex(16)
        self._ticket = _ReportTicket(token, source, content_sha256(raw))
        return token

    def read(self, source: ReportSource, token: str) -> dict[str, object]:
        ticket = self._ticket
        if ticket is None or ticket.token != token or ticket.source != source:
            raise ValueError("Report continuation expired or belongs to a different source.")
        require_safe_export_file(source.path)
        try:
            with source.path.open("rb") as stream:
                data = stream.read(_MAX_REPORT_BYTES + 1)
            require_safe_export_file(source.path)
            if len(data) > _MAX_REPORT_BYTES:
                raise ValueError("Saved report exceeds the continuation size limit.")
            raw = json.loads(data)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("Saved report is unavailable or invalid; run a fresh check.") from exc
        if not isinstance(raw, dict) or content_sha256(raw) != ticket.digest:
            raise ValueError("Saved report changed; run a fresh check.")
        return raw


def _valid_erc_entries(value: object) -> bool:
    if not isinstance(value, list):
        return False
    return all(
        isinstance(entry, dict)
        and isinstance(entry.get("items", []), list)
        and all(isinstance(item, dict) for item in entry.get("items", []))
        for entry in value
    )


def valid_erc_report(raw: object) -> bool:
    """Recognize native per-sheet or legacy flat ERC lists, rejecting empty evidence."""
    if not isinstance(raw, dict):
        return False
    if "list_complete" in raw and raw["list_complete"] is not True:
        return False
    if "violations" in raw and not _valid_erc_entries(raw["violations"]):
        return False
    if "sheets" not in raw:
        return "violations" in raw
    sheets = raw["sheets"]
    if not isinstance(sheets, list):
        return False
    return ("violations" in raw or bool(sheets)) and all(
        isinstance(sheet, dict) and _valid_erc_entries(sheet.get("violations")) for sheet in sheets
    )


def _compact_text(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[:limit] + "…"


def _compact_finding(finding: Finding) -> Finding:
    return finding.model_copy(
        update={
            "description": _compact_text(finding.description, 512),
            "location": _compact_text(finding.location, 256),
            "evidence": [],
            "metadata": {},
        }
    )


def bounded_report_view(
    full: VerdictReport,
    raw: dict[str, object] | None,
    limit: int,
    *,
    offset: int = 0,
    token: str | None = None,
    report_kept: bool = True,
) -> VerdictReport:
    """Keep the complete computed verdict while omitting redundant raw detail.

    The content digest identifies parsed native JSON, not file bytes. A ticket
    permits bounded continuation only while the saved report and checked local
    inputs match; it is not an attestation of live GUI or library state.
    Without a kept report, the next findings come from running the check again.
    """
    if not 0 <= limit <= MAX_DETAIL_FINDINGS:
        raise ValueError("detail_limit must be between 0 and 20.")
    if raw is None or not full.metadata.get("available"):
        # Always retain environment/schema failure diagnostics.
        return full
    total = len(full.findings)
    if offset < 0 or (offset and (offset >= total or not limit)):
        raise ValueError("detail_offset is outside the report or requires a positive limit.")
    selected = [_compact_finding(finding) for finding in full.findings[offset : offset + limit]]
    metadata = dict(full.metadata)
    if isinstance(metadata.get("violations"), list):
        del metadata["violations"]
    digest = content_sha256(raw)
    end = offset + len(selected)
    metadata.update(
        {
            "detail_mode": "bounded",
            "detail_limit": limit,
            "detail_offset": offset,
            "report_token": token,
            "continuation_available": token is not None,
            "next_offset": end if (token or not report_kept) and end < total else None,
            "total_findings": total,
            "returned_findings": len(selected),
            "omitted_findings": total - len(selected),
            "finding_severity_counts": dict(Counter(f.severity for f in full.findings)),
            "full_native_evidence_omitted": True,
            "report_content_sha256": digest,
            "report_path_may_be_overwritten": report_kept,
        }
    )
    if not report_kept:
        report_lines = [
            f"- Parsed native JSON SHA-256: {digest}",
            "- The report file was not kept. For more findings, run the check again "
            "with detail_offset set to next_offset.",
        ]
    else:
        report_lines = [
            f"- Report file: {metadata['report_path']} (may be overwritten by another run).",
            f"- Parsed native JSON SHA-256: {digest}",
            "- Continuation requires an unchanged saved report and checked local inputs."
            if token
            else "- Continuation unavailable; use the full saved report.",
        ]
    text = "\n".join(
        [
            full.summary,
            f"- Complete-result verdict: {full.verdict}",
            f"- Findings returned: {len(selected)} of {total} at offset {offset}; "
            f"{total - len(selected)} omitted.",
            "- Finding details may be shortened; full native JSON is not inline.",
            *report_lines,
            "This is a bounded view, not proof of current source state.",
        ]
    )
    return full.model_copy(
        update={
            "text": text,
            "metadata": metadata,
            "findings": selected,
            "evidence": [{"report_path": metadata["report_path"], "report_content_sha256": digest}],
        }
    )
