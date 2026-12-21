"""Build the committed MCP tool schema snapshot.

The snapshot records, for every tool exposed by any profile, a digest of its
input schema, output schema and annotations, plus each profile's tool set.
A dependency update that silently changes generated tool schemas (for example
a Pydantic or MCP SDK release) fails the snapshot test instead of reaching
clients. Regenerate intentionally with ``python scripts/build_tool_schema_snapshot.py --write``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_PATH = ROOT / "contracts" / "tool-schema-snapshot.json"
SCHEMA_VERSION = 1


def _digest(value: object) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _annotations(tool: object) -> dict[str, Any] | None:
    annotations = getattr(tool, "annotations", None)
    if annotations is None:
        return None
    return cast(dict[str, Any], annotations.model_dump(mode="json", exclude_none=True))


def build() -> dict[str, Any]:
    from kicad_mcp.operating_modes import OperatingMode
    from kicad_mcp.server import build_server
    from kicad_mcp.tools.router import available_profiles

    tools: dict[str, dict[str, Any]] = {}
    profiles: dict[str, dict[str, Any]] = {}
    for profile in sorted(available_profiles()):
        server = cast(Any, build_server(profile))
        server.operating_mode = OperatingMode.EXPERIMENTAL
        server.allow_experimental_tools = True
        server.filter_runtime_tools = False
        names = []
        for tool in server.list_tools_sync():
            names.append(tool.name)
            entry = {
                "input_schema": _digest(tool.input_schema or {}),
                "output_schema": _digest(tool.output_schema or {}),
                "annotations": _digest(_annotations(tool) or {}),
            }
            previous = tools.setdefault(tool.name, entry)
            if previous != entry:
                raise ValueError(f"tool {tool.name!r} has a profile-dependent schema")
        names.sort()
        profiles[profile] = {"count": len(names), "tools": _digest(names)}
    return {
        "schemaVersion": SCHEMA_VERSION,
        "profiles": profiles,
        "tools": dict(sorted(tools.items())),
    }


def render(snapshot: dict[str, Any]) -> str:
    return json.dumps(snapshot, indent=2, sort_keys=False) + "\n"


def diff(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    """Describe snapshot drift in reviewable terms."""
    lines: list[str] = []
    old_tools, new_tools = expected.get("tools", {}), actual.get("tools", {})
    for name in sorted(set(new_tools) - set(old_tools)):
        lines.append(f"added tool: {name}")
    for name in sorted(set(old_tools) - set(new_tools)):
        lines.append(f"removed tool: {name}")
    for name in sorted(set(old_tools) & set(new_tools)):
        changed = [
            key for key in new_tools[name] if new_tools[name][key] != old_tools[name].get(key)
        ]
        if changed:
            lines.append(f"changed tool: {name} ({', '.join(changed)})")
    old_profiles, new_profiles = expected.get("profiles", {}), actual.get("profiles", {})
    for profile in sorted(set(old_profiles) | set(new_profiles)):
        if old_profiles.get(profile) != new_profiles.get(profile):
            lines.append(f"changed profile tool set: {profile}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="rewrite the committed snapshot")
    args = parser.parse_args(argv)
    snapshot = build()
    if args.write:
        SNAPSHOT_PATH.write_text(render(snapshot), encoding="utf-8")
        print(f"wrote {SNAPSHOT_PATH.relative_to(ROOT)} ({len(snapshot['tools'])} tools)")
        return 0
    committed = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    drift = diff(committed, snapshot)
    for line in drift:
        print(line, file=sys.stderr)
    return 1 if drift else 0


if __name__ == "__main__":
    raise SystemExit(main())
