"""Opt-in compact views of complete validation verdicts, never new verdicts."""

from __future__ import annotations

import hashlib
import json
from collections import Counter

from ..models.verdict import Finding, VerdictReport

MAX_DETAIL_FINDINGS = 20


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
    full: VerdictReport, raw: dict[str, object] | None, limit: int
) -> VerdictReport:
    """Keep the complete computed verdict while omitting redundant raw detail.

    The content digest identifies the parsed native JSON, not the current source
    revision or file bytes. The existing report path may be overwritten by
    another run. This view is not a paging or current-state attestation API.
    """
    if not 0 <= limit <= MAX_DETAIL_FINDINGS:
        raise ValueError("detail_limit must be between 0 and 20.")
    if raw is None or not full.metadata.get("available"):
        # Always retain environment/schema failure diagnostics.
        return full
    selected = [_compact_finding(finding) for finding in full.findings[:limit]]
    total = len(full.findings)
    metadata = dict(full.metadata)
    if isinstance(metadata.get("violations"), list):
        del metadata["violations"]
    digest = hashlib.sha256(
        json.dumps(raw, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    metadata.update(
        {
            "detail_mode": "bounded",
            "detail_limit": limit,
            "total_findings": total,
            "returned_findings": len(selected),
            "omitted_findings": total - len(selected),
            "finding_severity_counts": dict(Counter(f.severity for f in full.findings)),
            "full_native_evidence_omitted": True,
            "report_content_sha256": digest,
            "report_path_may_be_overwritten": True,
        }
    )
    text = "\n".join(
        [
            full.summary,
            f"- Complete-result verdict: {full.verdict}",
            f"- Findings returned: {len(selected)} of {total}; {total - len(selected)} omitted.",
            "- Finding details may be shortened; full native JSON is not inline.",
            f"- Report file: {metadata['report_path']} (may be overwritten by another run).",
            f"- Parsed native JSON SHA-256: {digest}",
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
