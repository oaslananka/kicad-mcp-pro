"""Every MCP tool schema change must be an intentional, reviewed snapshot update."""

from __future__ import annotations

import json

from scripts.build_tool_schema_snapshot import SNAPSHOT_PATH, build, diff, render


def test_tool_schemas_match_committed_snapshot() -> None:
    committed = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    current = build()
    drift = diff(committed, current)
    assert not drift, (
        "MCP tool schemas changed; review the client-visible change and run "
        "`uv run python scripts/build_tool_schema_snapshot.py --write`:\n" + "\n".join(drift)
    )
    assert SNAPSHOT_PATH.read_text(encoding="utf-8") == render(current)


def test_snapshot_covers_every_profile_and_a_full_tool_surface() -> None:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    assert snapshot["schemaVersion"] == 1
    assert snapshot["profiles"]["full"]["count"] == len(snapshot["tools"])
    for entry in snapshot["tools"].values():
        assert set(entry) == {"input_schema", "output_schema", "annotations"}
        assert all(len(value) == 64 for value in entry.values())


def test_snapshot_diff_reports_changed_tools() -> None:
    base = {"tools": {"a": {"input_schema": "1"}, "b": {"input_schema": "1"}}, "profiles": {}}
    new = {"tools": {"a": {"input_schema": "2"}, "c": {"input_schema": "1"}}, "profiles": {}}
    assert diff(base, new) == [
        "added tool: c",
        "removed tool: b",
        "changed tool: a (input_schema)",
    ]
