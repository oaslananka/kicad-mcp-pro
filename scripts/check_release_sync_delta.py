"""Validate an untrusted generated release PR delta before a trusted writer uses it.

Accept only modifications of existing regular non-executable generated files.
This is a path and mode boundary, not semantic approval of generated contents.
"""

from __future__ import annotations

import argparse
import re
import sys
import tomllib
from pathlib import Path

_ALLOWED_PATHS = frozenset(
    {
        b"uv.lock",
        b"plugin.json",
        b"mcp.json",
        b"integrations/gemini-cli/kicad-mcp-pro/gemini-extension.json",
        b"packages/mcp-npm/README.md",
        b"src/kicad_mcp/__init__.py",
        b"server.json",
        b"packages/mcp-npm/package.json",
        b"docs/faq.md",
        b"ROADMAP.md",
        b"contracts/tool-effect-manifest.json",
        b"integrations/common/capability-catalog.json",
    }
)
_RAW_MODIFICATION = re.compile(rb":100644 100644 [0-9a-f]{40} [0-9a-f]{40} M")
_MAX_DELTA_BYTES = 16_384
_MAX_FILE_BYTES = 4 * 1024 * 1024
_LOCK_VERSION = re.compile(
    rb'(\[\[package\]\]\nname = "kicad-mcp-pro"\nversion = ")\d+\.\d+\.\d+'
    rb'("\nsource = \{ editable = "\." \}\n)'
)
_INIT_VERSION = re.compile(
    rb'(?m)^(__version__ = ")\d+\.\d+\.\d+(" {2}# x-release-please-version)$'
)


def validate_delta(raw: bytes) -> tuple[str, ...]:
    """Check NUL-delimited git diff --raw --no-renames --abbrev=40 output."""
    if not raw or len(raw) > _MAX_DELTA_BYTES or not raw.endswith(b"\0"):
        raise ValueError("missing, oversized or truncated release sync delta")
    records = raw[:-1].split(b"\0")
    if len(records) % 2:
        raise ValueError("malformed release sync delta")
    paths: set[bytes] = set()
    accepted: list[str] = []
    for header, path in zip(records[::2], records[1::2], strict=True):
        if not _RAW_MODIFICATION.fullmatch(header):
            raise ValueError("release sync must modify existing non-executable files only")
        if path not in _ALLOWED_PATHS or path in paths:
            raise ValueError("unexpected or duplicate release sync path")
        paths.add(path)
        accepted.append(path.decode("ascii"))
    return tuple(accepted)


def _project_version(project: bytes) -> bytes:
    data = tomllib.loads(project.decode("utf-8")).get("project")
    if not isinstance(data, dict) or data.get("name") != "kicad-mcp-pro":
        raise ValueError("expected canonical project metadata")
    version = data.get("version")
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version, flags=re.ASCII):
        raise ValueError("expected stable project version")
    return version.encode("ascii")


def _version_only(before: bytes, after: bytes, project: bytes, pattern: re.Pattern[bytes]) -> None:
    version = _project_version(project)
    expected, count = pattern.subn(lambda match: match[1] + version + match[2], before)
    if count != 1 or after != expected:
        raise ValueError("release sync permits only the exact project version refresh")


def refresh_lock_version(before: bytes, project: bytes) -> bytes:
    """Refresh the one editable root version without a dependency resolver."""
    version = _project_version(project)
    expected, count = _LOCK_VERSION.subn(lambda match: match[1] + version + match[2], before)
    if count != 1:
        raise ValueError("release sync requires exactly one editable root version")
    return expected


def validate_lock_update(before: bytes, after: bytes, project: bytes) -> None:
    """No resolver-driven dependency changes may enter the PR via metadata sync."""
    _version_only(before, after, project, _LOCK_VERSION)


def validate_init_update(before: bytes, after: bytes, project: bytes) -> None:
    """Keep package initializer code unchanged except for the version literal."""
    _version_only(before, after, project, _INIT_VERSION)


def _read_bounded(path: Path) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(_MAX_FILE_BYTES + 1)
    if len(data) > _MAX_FILE_BYTES:
        raise ValueError("version validation input exceeds size limit")
    return data


def _validate_version_paths(
    paths: tuple[str, ...], before: Path | None, after: Path | None
) -> None:
    checks = {
        "uv.lock": ("uv.lock", validate_lock_update),
        "src/kicad_mcp/__init__.py": ("__init__.py", validate_init_update),
    }
    for path in paths:
        if path not in checks:
            continue
        if before is None or after is None:
            raise ValueError("version refresh requires exact before and after blobs")
        name, verify = checks[path]
        verify(
            _read_bounded(before / name),
            _read_bounded(after / name),
            _read_bounded(before / "pyproject.toml"),
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    args = parser.parse_args(argv)
    try:
        paths = validate_delta(sys.stdin.buffer.read(_MAX_DELTA_BYTES + 1))
        _validate_version_paths(paths, args.before, args.after)
    except (OSError, ValueError) as exc:
        print(f"Release sync denied: {exc}", file=sys.stderr)
        return 1
    print(f"Validated {len(paths)} generated release metadata paths.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
