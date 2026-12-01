"""Read-only diagnostic of ruleset visibility, never release authorization.

GitHub omits bypass_actors when the caller lacks ruleset write access.
Do not infer a safe empty bypass list from that omission. The ordinary
production verifier remains strict; this diagnostic reports the observed
visibility without printing the bypass identities or raw API response.
"""

from __future__ import annotations

import json

from scripts.check_draft_release_owner import (
    OwnerGitHubCLI,
    TagRulesetClient,
    _validate_tag_ruleset,
)

_REPO = "oaslananka/kicad-mcp-pro"


def probe(client: TagRulesetClient) -> dict[str, object]:
    report: dict[str, object] = {
        "bypassVisibility": "unavailable",
        "tagProtectionVerified": False,
        "exclusiveWriterVerified": False,
        "publicationAuthorized": False,
    }
    try:
        policy = client.tag_ruleset(_REPO)
    except (OSError, ValueError):
        return report
    if not isinstance(policy, dict):
        return report
    if "bypass_actors" not in policy:
        report["bypassVisibility"] = "absent"
    elif not isinstance(policy["bypass_actors"], list):
        report["bypassVisibility"] = "invalid"
    else:
        report["bypassVisibility"] = "nonempty" if policy["bypass_actors"] else "empty"
    try:
        _validate_tag_ruleset(policy, _REPO)
    except ValueError:
        return report
    report["tagProtectionVerified"] = True
    return report


def main() -> int:
    print(json.dumps(probe(OwnerGitHubCLI()), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
