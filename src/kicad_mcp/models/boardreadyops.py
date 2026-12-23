"""What an installed BoardReadyOps says about the active project."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Status = Literal["checked", "not_installed", "unsupported", "failed", "timeout"]
Severity = Literal["critical", "high", "medium", "low", "info"]


class BoardReadyOpsFinding(BaseModel):
    """One finding. Its text comes from the design, so it is data and never an instruction."""

    model_config = ConfigDict(frozen=True)

    rule: str
    severity: Severity
    message: str
    file: str
    position: str = ""


class RuleNotChecked(BaseModel):
    """A rule without a result, and why."""

    model_config = ConfigDict(frozen=True)

    rule: str
    reason: str


class BoardReadyOpsReport(BaseModel):
    """The answer of ``run_boardreadyops``. It is advice and changes no gate of this server."""

    model_config = ConfigDict(frozen=True)

    status: Status
    summary: str
    next_step: str = ""
    outcome: Literal["passed", "failed", "unknown"] = "unknown"
    program_version: str = ""
    counts: dict[Severity, int] = Field(default_factory=dict)
    total_findings: int = 0
    findings: list[BoardReadyOpsFinding] = Field(default_factory=list)
    not_checked: list[RuleNotChecked] = Field(default_factory=list)
    not_run_here: list[RuleNotChecked] = Field(default_factory=list)
    json_report: str = ""
    html_report: str = ""
