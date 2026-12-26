"""Shared product color and information-density contract for HTTP surfaces."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLOUD = ROOT / "apps/cloud/src/ui-styles.ts"
LOCAL = ROOT / "src/kicad_mcp/web/dashboard.py"


def test_local_and_cloud_share_a_copper_accent_with_visible_focus() -> None:
    cloud = CLOUD.read_text(encoding="utf-8")
    local = LOCAL.read_text(encoding="utf-8")
    assert re.search(r"--accent:\s*#e0924a\s*;", local, flags=re.I)
    assert re.search(r"--bg:\s*#0e0d0b\s*;", local, flags=re.I)
    light, dark = re.findall(r"--accent:\s*light-dark\((#[0-9a-f]{6}),\s*(#[0-9a-f]{6})\)", cloud)[
        0
    ]
    for color in (light, dark, "#e0924a"):
        red, green, blue = (int(color[index : index + 2], 16) for index in (1, 3, 5))
        assert red > green > blue, "copper: warm, never the former cyan"
    for source in (cloud, local):
        assert "#00daf3" not in source.lower()
        assert "#00d8f5" not in source.lower()
        assert "rgba(0,218,243" not in source.replace(" ", "").lower()
        assert "focus-visible" in source
        assert "prefers-reduced-motion" in source
    assert "prefers-color-scheme: light" in local
    assert re.search(r"color-scheme:\s*light dark", cloud)


def test_local_first_steps_are_compact_and_distinct_from_buttons() -> None:
    source = LOCAL.read_text(encoding="utf-8")
    assert "gp-steps" in source
    assert 'class="gp-card gp-project"' in source
    assert 'id="gpSaveProject"' in source
    assert 'id="gpAiPreview"' in source
    assert 'id="gpCloudPair"' in source
    assert "gp-card" in source
    assert "grid-template-columns:repeat(2,minmax(0,1fr))" in source.replace(" ", "")
    assert "prefers-reduced-motion" in source
