"""Check the hosted connector's directory package and write one ZIP for each host."""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "integrations/cloud-directory-plugin"
SKILL = "skills/kicad-projects/SKILL.md"
ARCHIVES = {
    "chatgpt": ("plugin.json", "mcp.json", "assets/logo.png", SKILL),
    "claude": (".claude-plugin/plugin.json", ".mcp.json", SKILL),
}
# https://developers.openai.com/plugins/deploy/submission, read on 2026-12-26.
TEXT_LIMITS = {
    "displayName": 30,
    "shortDescription": 30,
    "longDescription": 4000,
    "developerName": 80,
}
LINKS = ("websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL")
MAX_PROMPTS, MAX_PROMPT_LENGTH = 3, 128
POSITIVE_CASES, NEGATIVE_CASES = 5, 3
MIN_ICON, MAX_ICON = 48, 4096


def _listing_problems(listing: dict[str, Any]) -> list[str]:
    problems = [
        f"{field} must have 1 to {limit} characters"
        for field, limit in TEXT_LIMITS.items()
        if not 1 <= len(listing.get(field, "")) <= limit
    ]
    if re.search(r"\b(MCP|plugin)\b", listing.get("displayName", ""), re.IGNORECASE):
        problems.append("displayName must not contain MCP or Plugin")
    for field in LINKS:
        link = urlsplit(listing.get(field, ""))
        if link.scheme != "https" or not link.hostname or link.username:
            problems.append(f"{field} must be a public HTTPS address")
    prompts = listing.get("defaultPrompt", [])
    if len(prompts) > MAX_PROMPTS or len(set(prompts)) != len(prompts):
        problems.append(f"defaultPrompt allows {MAX_PROMPTS} different prompts")
    if any(len(prompt) > MAX_PROMPT_LENGTH for prompt in prompts):
        problems.append(f"a default prompt has more than {MAX_PROMPT_LENGTH} characters")
    return problems


def _case_problems(cases: dict[str, Any]) -> list[str]:
    problems = []
    for kind, count in (("positive", POSITIVE_CASES), ("negative", NEGATIVE_CASES)):
        if len(cases.get(kind, [])) != count:
            problems.append(f"review needs exactly {count} {kind} test cases")
    return problems


def _icon_problems(icon: Path) -> list[str]:
    header = icon.read_bytes()[:24]
    if header[:8] != b"\x89PNG\r\n\x1a\n":
        return ["the logo must be a PNG file"]
    width, height = struct.unpack(">II", header[16:24])
    if width != height or not MIN_ICON <= width <= MAX_ICON:
        return ["the logo must be square, 48 to 4096 pixels"]
    return []


def package_problems(package: Path = PACKAGE) -> list[str]:
    """Return every listing rule that the package breaks."""
    plugin = json.loads((package / "plugin.json").read_text(encoding="utf-8"))
    extension = plugin["extensions"]["com.openai"]
    return [
        *_listing_problems(extension["interface"]),
        *_case_problems(extension["review"]["test_cases"]),
        *_icon_problems(package / extension["interface"]["logo"]),
    ]


def write_archives(out: Path, package: Path = PACKAGE) -> list[Path]:
    """Write the archives with fixed timestamps, so equal files give equal archives."""
    version = json.loads((package / "plugin.json").read_text(encoding="utf-8"))["version"]
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for host, names in ARCHIVES.items():
        target = out / f"design-tools-for-kicad-{version}-{host}.zip"
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in names:
                archive.writestr(zipfile.ZipInfo(name), (package / name).read_bytes())
        written.append(target)
    return written


def main() -> int:
    """Check the package, then write the archives."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="folder for the archives")
    options = parser.parse_args()
    problems = package_problems()
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    for archive in write_archives(options.out):
        print(archive)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
