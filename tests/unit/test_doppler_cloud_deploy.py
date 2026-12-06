"""Offline contract tests for Doppler secret injection and host deployment gates."""

from __future__ import annotations

import json
import sys
import unittest
import urllib.error
from pathlib import Path
from typing import Any

EXAMPLE_SERVICE_VALUE = "nonsecret-stub"

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import cloud_deploy as cloud  # noqa: E402
import doppler_secret as secret  # noqa: E402

SHA = "a" * 40
OTHER = "b" * 40


class FakeResponse:
    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *_: object) -> None:
        return False

    def read(self, _: object = None) -> bytes:
        return json.dumps(self.data).encode("utf-8")


class SecretContracts(unittest.TestCase):
    def test_protected_main_reader_fetches_single_key(self) -> None:
        requests = []

        def fake_open(request, timeout):
            self.assertEqual(timeout, 12)
            requests.append(request)
            return FakeResponse({"value": {"computed": "fixture-value"}})

        result = secret.get_secret("PUBLIC_ORIGIN", token=EXAMPLE_SERVICE_VALUE, opener=fake_open)
        self.assertEqual(result, "fixture-value")
        self.assertEqual(len(requests), 1)
        self.assertIn("config=main", requests[0].full_url)
        self.assertIn("name=PUBLIC_ORIGIN", requests[0].full_url)

    def test_reader_rejects_every_other_config(self) -> None:
        for wrong in ("ci", "deploy", "release", "gui-signing", "prd_cloud", "live-eval"):
            with self.assertRaisesRegex(secret.SecretError, "UNEXPECTED_DOPPLER_SECRET_SCOPE"):
                secret.get_secret("SONAR_TOKEN", token=EXAMPLE_SERVICE_VALUE, config=wrong)

    def test_reader_rejects_unresolved_empty_and_log_injection(self) -> None:
        for bad in ("", "x\r", "abc\nline", "$" + "{UNRESOLVED}"):

            def fake(_request, timeout, value=bad):
                return FakeResponse({"value": {"computed": value}})

            with self.assertRaises(secret.SecretError):
                secret.get_secret("PUBLIC_ORIGIN", token=EXAMPLE_SERVICE_VALUE, opener=fake)

    def test_reader_denies_redirects_and_hides_http_error(self) -> None:
        self.assertIsNone(
            secret.NoRedirect().redirect_request(
                object(), None, 302, "Found", {}, "https://untrusted.invalid"
            )
        )

        def failure(_request, timeout):
            raise urllib.error.HTTPError(
                "https://unused", 401, "response-contains-secret", {}, None
            )

        with self.assertRaisesRegex(secret.SecretError, "^DOPPLER_HTTP_401$"):
            secret.get_secret("PUBLIC_ORIGIN", token=EXAMPLE_SERVICE_VALUE, opener=failure)


class LocalEntryContracts(unittest.TestCase):
    def test_dispatch_does_not_supply_secrets_to_pr_jobs(self) -> None:
        package = json.loads((SCRIPTS.parent / "package.json").read_text(encoding="utf-8"))
        self.assertEqual(
            package["scripts"]["deploy"],
            "bash apps/cloud/scripts/deploy-host.sh update",
        )

    def test_bash_sync_has_explicit_scope_and_opt_in_apply(self) -> None:
        source = (SCRIPTS / "sync_doppler_github.sh").read_text(encoding="utf-8")
        self.assertIn('config="main"', source)
        self.assertIn('case "$1" in', source)
        self.assertIn("[[ $# -eq 1 ]]", source)
        self.assertIn("GITHUB_ACTIONS", source)
        self.assertIn("gh secret set", source)


class DeployContracts(unittest.TestCase):
    @staticmethod
    def ci_get(url: str, token: str | None = None) -> dict[str, Any]:
        if url.endswith("/branches/main"):
            return {"commit": {"sha": SHA}}
        if "/runs?" in url:
            return {
                "workflow_runs": [
                    {
                        "head_sha": SHA,
                        "head_branch": "main",
                        "event": "push",
                        "status": "completed",
                        "conclusion": "success",
                    }
                ]
            }
        raise AssertionError("Unexpected API: " + url)

    def test_ci_workflow_query_limits_remote_response_size(self) -> None:
        requests: list[str] = []

        def bounded_get(url: str, token: str | None = None) -> dict[str, Any]:
            requests.append(url)
            self.assertEqual(token, "github")
            return {"workflow_runs": []}

        for workflow in ("ci.yml", "cloud-ci.yml"):
            found = cloud._workflow_push_runs(
                "https://api.github.com/repos/oaslananka/kicad-mcp-pro",
                workflow,
                "github",
                bounded_get,
            )
            self.assertEqual(found, [])
        self.assertEqual(len(requests), 2)
        for url in requests:
            self.assertIn("branch=main", url)
            self.assertIn("event=push", url)
            self.assertIn("per_page=10", url)
            self.assertNotIn("per_page=100", url)

    def test_ci_requires_exact_successful_push_main(self) -> None:
        cloud.require_successful_ci(SHA, "github", self.ci_get)
        with self.assertRaisesRegex(cloud.DeployError, "^CI_IDENTITY_MISSING$"):
            cloud.require_successful_ci("invalid", "github", self.ci_get)

        def wrong_run(url, token=None):
            if "/runs?" in url:
                return {
                    "workflow_runs": [
                        {
                            "head_sha": OTHER,
                            "head_branch": "main",
                            "event": "push",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ]
                }
            return self.ci_get(url, token)

        with self.assertRaisesRegex(cloud.DeployError, "MAIN_CI_NOT_SUCCESSFUL"):
            cloud.require_successful_ci(SHA, "github", wrong_run)

    def test_cloud_ci_path_filtered_clean_main_is_accepted(self) -> None:
        def fake(url, token=None):
            if "/cloud-ci.yml/runs?" in url:
                return {
                    "workflow_runs": [
                        {
                            "head_sha": OTHER,
                            "head_branch": "main",
                            "event": "push",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ]
                }
            if "/compare/" in url:
                self.assertIn(OTHER + "..." + SHA, url)
                return {
                    "status": "ahead",
                    "files": [
                        {"filename": "docs/intro.md"},
                        {"filename": ".github/workflows/ci.yml"},
                    ],
                }
            return self.ci_get(url, token)

        cloud.require_successful_ci(SHA, "github", fake)

    def test_cloud_ci_path_filtered_changed_cloud_blocks(self) -> None:
        def fake(url, token=None):
            if "/cloud-ci.yml/runs?" in url:
                return {
                    "workflow_runs": [
                        {
                            "head_sha": OTHER,
                            "head_branch": "main",
                            "event": "push",
                            "status": "completed",
                            "conclusion": "success",
                        }
                    ]
                }
            if "/compare/" in url:
                return {"status": "ahead", "files": [{"filename": "apps/cloud/src/http.ts"}]}
            return self.ci_get(url, token)

        with self.assertRaisesRegex(cloud.DeployError, "CLOUD_CI_NOT_SUCCESSFUL_FOR_CHANGED_CODE"):
            cloud.require_successful_ci(SHA, "github", fake)

    def test_cloud_ci_nonancestor_and_truncated_diff_block(self) -> None:
        def build_getter(comparison: dict[str, Any]):
            def fake(url: str, token: str | None = None):
                if "/cloud-ci.yml/runs?" in url:
                    return {
                        "workflow_runs": [
                            {
                                "head_sha": OTHER,
                                "head_branch": "main",
                                "event": "push",
                                "status": "completed",
                                "conclusion": "success",
                            }
                        ]
                    }
                if "/compare/" in url:
                    return comparison
                return self.ci_get(url, token)

            return fake

        for comparison in (
            {"status": "diverged", "files": []},
            {"status": "ahead", "files": [{"filename": "docs/readme.md"}] * 300},
        ):
            getter = build_getter(comparison)
            with self.assertRaises(cloud.DeployError):
                cloud.require_successful_ci(SHA, "github", getter)

    def test_ci_rechecks_moving_main_branch(self) -> None:
        def stale(url, token=None):
            if url.endswith("/branches/main"):
                return {"commit": {"sha": OTHER}}
            return self.ci_get(url, token)

        with self.assertRaisesRegex(cloud.DeployError, "^MAIN_SHA_CHANGED$"):
            cloud.require_successful_ci(SHA, "github", stale)

    def test_retired_deploy_workflow_cannot_load_production_credentials(self) -> None:
        root = SCRIPTS.parent
        self.assertFalse((root / ".github/workflows/cloud-deploy.yml").exists())
        workflow = (root / ".github/workflows/cloud-deploy-preflight.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("--verify-only", workflow)
        self.assertNotIn("DOPPLER_TOKEN", workflow)
        self.assertNotIn("--preflight-only", workflow)

    def test_public_repository_ci_can_be_checked_without_host_token(self) -> None:
        cloud.require_successful_ci(SHA, "", self.ci_get)
