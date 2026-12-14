from __future__ import annotations

import json
from pathlib import Path

from packaging.version import Version

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "integrations" / "chatgpt-app" / "apps-sdk"


def test_chatgpt_app_express5_dependency_policy() -> None:
    package = json.loads((APP / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((APP / "package-lock.json").read_text(encoding="utf-8"))

    # Keep Express 5 and package-lock synchronized across reviewed updates;
    # do not freeze the test to the previous dependency release.
    express = package["dependencies"]["express"]
    assert express.startswith("5.")
    assert express.count(".") == 2
    assert all(part.isdigit() for part in express.split("."))
    hono_override = package["overrides"]["@hono/node-server"]
    assert Version(hono_override) >= Version("2.1.6")
    hono_version = package["overrides"]["hono"]
    assert Version("4.13.16") <= Version(hono_version) < Version("5")
    sdk_hono_range = lock["packages"]["node_modules/@modelcontextprotocol/sdk"]["dependencies"][
        "hono"
    ]
    assert sdk_hono_range.startswith("^4.")
    assert Version(hono_version) >= Version(sdk_hono_range[1:])
    fast_uri_override = package["overrides"]["fast-uri"]
    assert Version("4.2.3") <= Version(fast_uri_override) < Version("5")
    ip_address_override = package["overrides"]["ip-address"]
    qs_override = package["overrides"]["qs"]
    # Renovate may patch these versions; keep reviewed floors and lockfile parity.
    assert Version("10.7.4") <= Version(ip_address_override) < Version("11")
    assert Version("6.16.1") <= Version(qs_override) < Version("7")
    assert package["overrides"] == {
        "@hono/node-server": hono_override,
        "hono": hono_version,
        "fast-uri": fast_uri_override,
        "qs": qs_override,
        "ip-address": ip_address_override,
    }
    assert lock["packages"]["node_modules/fast-uri"]["version"] == fast_uri_override
    assert lock["packages"]["node_modules/qs"]["version"] == qs_override
    assert lock["packages"]["node_modules/ip-address"]["version"] == ip_address_override
    assert lock["packages"]["node_modules/hono"]["version"] == hono_version
    assert lock["packages"]["node_modules/@hono/node-server"]["version"] == hono_override
    assert lock["packages"][""]["dependencies"]["express"] == express
    assert lock["packages"]["node_modules/express"]["version"] == express
    # Dependabot can upgrade this compatible transitive dependency independently.
    # Enforce the Express 5 declared semver floor and major version rather than
    # pinning a previous lockfile value (see dependency PR #1443).
    body_parser_range = lock["packages"]["node_modules/express"]["dependencies"]["body-parser"]
    body_parser_version = lock["packages"]["node_modules/body-parser"]["version"]
    assert body_parser_range.startswith("^2.")
    lower_bound = tuple(int(part) for part in body_parser_range[1:].split("."))
    installed = tuple(int(part) for part in body_parser_version.split("."))
    assert len(lower_bound) == len(installed) == 3
    assert installed[0] == lower_bound[0] == 2
    assert installed >= lower_bound
    assert "node_modules/@modelcontextprotocol/sdk/node_modules/body-parser" not in lock["packages"]
