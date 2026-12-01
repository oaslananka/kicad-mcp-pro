"""User-first local project / AI / optional Cloud flow contract."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from kicad_mcp import cloud_user_cli
from kicad_mcp.config import reset_config
from kicad_mcp.web import owner_routes
from kicad_mcp.web.dashboard import DASHBOARD_HTML
from kicad_mcp.web.routes import web_routes

ORIGIN = "http://127.0.0.1:3334"


@pytest.fixture
def owner_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("KICAD_MCP_HOST", "127.0.0.1")
    monkeypatch.setenv("KICAD_MCP_PORT", "3334")
    reset_config()
    with TestClient(
        Starlette(routes=web_routes), base_url=ORIGIN, client=("127.0.0.1", 50000)
    ) as browser:
        yield browser
    reset_config()


def owner_headers(browser: TestClient) -> dict[str, str]:
    result = browser.get("/api/owner/session")
    assert result.status_code == 200
    return {"Origin": ORIGIN, "X-KiCad-Owner-CSRF": result.json()["csrf_token"]}


def test_project_picker_never_works_without_same_origin_csrf(
    owner_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    browser = owner_client
    calls: list[str] = []

    def choose() -> Path:
        calls.append("picker")
        return tmp_path

    monkeypatch.setattr(cloud_user_cli, "_browse_local_project_folder", choose)
    assert browser.post("/api/owner/project/browse", json={}).status_code == 403
    token = owner_headers(browser)
    assert (
        browser.post("/api/owner/project/browse", json={}, headers={"Origin": ORIGIN}).status_code
        == 403
    )
    assert (
        browser.post(
            "/api/owner/project/browse",
            json={},
            headers={**token, "Origin": "https://evil.example"},
        ).status_code
        == 403
    )
    assert calls == []
    assert (
        browser.post("/api/owner/project/select", json={"project_dir": str(tmp_path)}).status_code
        == 403
    )
    assert (
        browser.post(
            "/api/owner/project/select",
            json={"project_dir": str(tmp_path)},
            headers={"Origin": ORIGIN},
        ).status_code
        == 403
    )
    assert (
        browser.post(
            "/api/owner/project/select",
            json={"project_dir": str(tmp_path), "host": "other"},
            headers=token,
        ).status_code
        == 400
    )

    selected = browser.post("/api/owner/project/browse", json={}, headers=token)
    assert selected.status_code == 200
    assert selected.json() == {"project_dir": str(tmp_path.resolve())}
    assert calls == ["picker"]


def test_recent_project_is_a_hint_not_authority_after_restart(
    owner_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kicad_mcp.services import local_project_preference

    preference = tmp_path.resolve() / "dashboard"
    monkeypatch.setattr(local_project_preference, "_preference_root", lambda: preference)
    project = tmp_path.resolve() / "My board"
    project.mkdir()
    (project / "demo.kicad_pro").write_text("{}", encoding="utf-8")
    headers = owner_headers(owner_client)
    response = owner_client.post(
        "/api/owner/project/select", json={"project_dir": str(project)}, headers=headers
    )
    assert response.status_code == 200
    assert response.json()["recent_project_saved"] is True
    monkeypatch.delenv("KICAD_MCP_PROJECT_DIR", raising=False)
    reset_config()
    with TestClient(
        Starlette(routes=web_routes), base_url=ORIGIN, client=("127.0.0.1", 50001)
    ) as restarted:
        assert restarted.get("/api/experience").status_code == 403
        headers = owner_headers(restarted)
        experience = restarted.get("/api/experience").json()
        assert experience["project"] is None
        assert experience["recent_project"] == str(project.resolve())
        assert (
            restarted.post(
                "/api/owner/project/select", json={"project_dir": str(project)}
            ).status_code
            == 403
        )
        applied = restarted.post(
            "/api/owner/project/select", json={"project_dir": str(project)}, headers=headers
        )
        assert applied.status_code == 200
        assert restarted.get("/api/experience").json()["project"]["valid"] is True


def test_recent_project_persistence_failure_preserves_active_selection(
    owner_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kicad_mcp.services import local_project_preference

    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    monkeypatch.setattr(local_project_preference, "_preference_root", lambda: blocked)
    project = tmp_path / "board"
    project.mkdir()
    (project / "demo.kicad_pro").write_text("{}", encoding="utf-8")
    headers = owner_headers(owner_client)
    response = owner_client.post(
        "/api/owner/project/select", json={"project_dir": str(project)}, headers=headers
    )
    assert response.status_code == 200
    assert response.json()["recent_project_saved"] is False
    assert owner_client.get("/api/experience").json()["project"]["valid"] is True


def test_native_picker_cancellation_is_recoverable(
    owner_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    browser = owner_client

    def cancel() -> Path:
        raise ValueError("cancelled")

    monkeypatch.setattr(cloud_user_cli, "_browse_local_project_folder", cancel)
    response = browser.post("/api/owner/project/browse", json={}, headers=owner_headers(browser))
    assert response.status_code == 409
    assert "Click Browse to try again" in response.json()["error"]
    assert "cancelled" not in response.text


def test_dashboard_exposes_one_first_use_path_and_optional_cloud() -> None:
    html = DASHBOARD_HTML
    assert 'class="gp-steps"' in html
    assert html.count('class="gp-card') == 3
    assert 'id="gpBrowse"' in html
    assert 'id="gpSaveProject"' in html
    assert 'id="gpAiPreview"' in html
    assert 'id="gpAiApply"' in html
    assert 'id="gpCloudPair"' in html
    assert 'id="gpCheckPair"' in html
    assert 'id="gpCancelPair"' in html
    assert 'id="gpEnableConnector"' in html
    assert "gpLoadProject();" in html
    assert "Cloud is optional." in html
    assert "Cloud access has not been verified" in html


def test_ai_configuration_requires_preview_then_explicit_apply() -> None:
    html = DASHBOARD_HTML
    assert "/api/owner/client-config/preview/" in html
    assert "/api/owner/client-config/apply/" in html
    assert "gpClientPreview = {client, confirmation: data.confirmation}" in html
    assert "gpAiPending" not in html
    assert "Open your AI app and verify its actual MCP connection" in html


def test_windows_connector_enable_and_disable_use_owner_scheduler(
    owner_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kicad_mcp import cloud_windows_connector, cloud_windows_task_scheduler
    from kicad_mcp.services.connector_lifecycle import ConnectorLifecycleManager

    # Exercise Windows behavior on Linux CI without mutating global os.name.
    monkeypatch.setattr(owner_routes, "os", SimpleNamespace(name="nt"))
    calls: list[str] = []
    registered = object()
    monkeypatch.setattr(owner_routes, "_windows_registration_state", lambda _: "registered")

    def start(project: object, *, owner_confirm) -> None:
        assert project is registered
        assert owner_confirm(project)
        calls.append("enable")

    monkeypatch.setattr(cloud_windows_connector, "selected_project", lambda: registered)
    monkeypatch.setattr(cloud_windows_task_scheduler, "enable_windows_connector", start)
    monkeypatch.setattr(
        cloud_windows_task_scheduler,
        "scheduler_state",
        lambda: "Scheduled (connection unverified)",
    )
    monkeypatch.setattr(
        cloud_windows_task_scheduler,
        "disable_windows_connector",
        lambda: calls.append("disable") or True,
    )
    owner_client.app.state.owner_services = SimpleNamespace(
        connector=ConnectorLifecycleManager(registry_root=tmp_path / "registry"),
        onboarding=object(),
        maintenance=object(),
    )
    headers = owner_headers(owner_client)
    enabled = owner_client.post("/api/cloud/connector/enable", headers=headers, json={})
    assert enabled.status_code == 200
    assert enabled.json() == {"ok": True, "status": "Scheduled (connection unverified)"}
    assert calls == ["enable"]

    disabled = owner_client.post("/api/cloud/connector/disable", headers=headers, json={})
    assert disabled.status_code == 200
    assert disabled.json() == {"ok": True, "status": "disabled"}
    assert calls == ["enable", "disable"]

    monkeypatch.setattr(cloud_windows_task_scheduler, "disable_windows_connector", lambda: False)
    unverified = owner_client.post("/api/cloud/connector/disable", headers=headers, json={})
    assert unverified.status_code == 409
    assert "unverified" in unverified.json()["error"]

    monkeypatch.setattr(cloud_windows_connector, "selected_project", lambda: None)
    no_project = owner_client.post("/api/cloud/connector/enable", headers=headers, json={})
    assert no_project.status_code == 409
    assert "No owner-selected" in no_project.json()["error"]

    monkeypatch.setattr(cloud_windows_connector, "selected_project", lambda: registered)
    monkeypatch.setattr(owner_routes, "_windows_registration_state", lambda _: "different_project")
    assert (
        owner_client.post("/api/cloud/connector/enable", headers=headers, json={}).status_code
        == 409
    )
    monkeypatch.setattr(owner_routes, "_windows_registration_state", lambda _: "registered")

    def broken_enable(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("private path never shown")

    monkeypatch.setattr(cloud_windows_task_scheduler, "enable_windows_connector", broken_enable)
    failed_enable = owner_client.post("/api/cloud/connector/enable", headers=headers, json={})
    assert failed_enable.status_code == 409
    assert failed_enable.json()["error"] == "Windows Connector could not be scheduled"

    def broken_disable():
        raise OSError("secret from Windows scheduler")

    monkeypatch.setattr(cloud_windows_task_scheduler, "disable_windows_connector", broken_disable)
    failed_disable = owner_client.post("/api/cloud/connector/disable", headers=headers, json={})
    assert failed_disable.status_code == 409
    assert failed_disable.json()["error"] == "Windows Connector shutdown could not be verified"


def test_windows_browser_approval_cannot_claim_cancelled(
    owner_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kicad_mcp.services.cloud_onboarding import OnboardingStep
    from kicad_mcp.services.cloud_windows_onboarding_ui import WindowsCloudOnboardingService

    monkeypatch.setattr(owner_routes, "os", SimpleNamespace(name="nt"))
    enrollment = WindowsCloudOnboardingService()
    monkeypatch.setattr(
        enrollment,
        "start_setup",
        lambda **_kwargs: SimpleNamespace(
            session_id="native-test",
            current_step=OnboardingStep.DEVICE_PAIRING_PENDING,
            approval_url=None,
            user_code=None,
        ),
    )
    monkeypatch.setattr(enrollment, "cancel_setup", lambda _sid: False)
    owner_client.app.state.owner_services = SimpleNamespace(
        onboarding=enrollment, connector=object(), maintenance=object()
    )
    headers = owner_headers(owner_client)
    started = owner_client.post(
        "/api/cloud/setup/start",
        headers=headers,
        json={"project_path": str(tmp_path)},
    )
    assert started.status_code == 200
    cancelled = owner_client.post(
        "/api/cloud/setup/cancel", headers=headers, json={"session_id": "native-test"}
    )
    assert cancelled.status_code == 409
    assert "Deny it in the browser" in cancelled.json()["error"]


def test_cloud_registration_never_claims_a_grant_or_autostarts_connector() -> None:
    html = DASHBOARD_HTML
    assert "/api/cloud/setup/start" in html
    assert "/api/cloud/setup/status" in html
    assert "/api/cloud/setup/cancel" in html
    assert "if (++gpPollCount < 90)" in html
    assert "gpTrustedCloudPairLink(data.approval_url)" in html
    assert "gpEnableConnector').addEventListener('click', gpEnableConnector)" in html
    assert "Cloud access is NOT verified" in html
    assert "project and AI-client grants" in html
    assert "gpPostOwner('/api/cloud/connector/' + action)" in html


@pytest.mark.skipif(os.name != "posix", reason="POSIX local registry")
def test_returning_connector_status_is_owner_only_and_project_bound(
    owner_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import hashlib
    import json

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from kicad_mcp.cloud_pair_keys import _save_owner_binding
    from kicad_mcp.services.connector_lifecycle import ConnectorLifecycleManager

    root = tmp_path / "registry"
    root.mkdir(mode=0o700)
    (root / "projects").mkdir(mode=0o700)
    (root / "keys").mkdir(mode=0o700)
    board = tmp_path / "board"
    board.mkdir()
    (board / "board.kicad_pro").write_text("{}", encoding="utf-8")
    project_id = "00000000-0000-4000-8000-000000000002"
    record = root / "projects" / f"{project_id}.json"
    record.write_text(
        json.dumps(
            {
                "ownerSub": "owner",
                "cloudOrigin": owner_routes.DEFAULT_CLOUD_ORIGIN,
                "deviceId": "00000000-0000-4000-8000-000000000001",
                "projectId": project_id,
                "keySlot": "00000000-0000-4000-8000-000000000003",
                "directory": str(board),
                "filenameStem": "board",
            }
        ),
        encoding="utf-8",
    )
    record.chmod(0o600)
    key = root / "keys" / "00000000-0000-4000-8000-000000000003.pem"
    signer = Ed25519PrivateKey.generate()
    key.write_bytes(
        signer.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    key.chmod(0o600)
    _save_owner_binding(
        key,
        origin=owner_routes.DEFAULT_CLOUD_ORIGIN,
        device_id="00000000-0000-4000-8000-000000000001",
        fingerprint=hashlib.sha256(
            signer.public_key().public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        ).hexdigest(),
        owner_sub="owner",
    )
    manager = ConnectorLifecycleManager(root)
    owner_client.app.state.owner_services = SimpleNamespace(connector=manager)
    actual_config = owner_routes.get_config()
    cfg = SimpleNamespace(host=actual_config.host, port=actual_config.port, project_dir=board)
    monkeypatch.setattr(owner_routes, "get_config", lambda: cfg)
    url = "/api/cloud/connector/status"
    assert owner_client.get(url).status_code == 403
    headers = owner_headers(owner_client)
    status = owner_client.get(url)
    assert status.headers["cache-control"] == "no-store"
    assert status.json() == {
        "registration": "registered",
        "state": "off",
        "can_start": True,
        "can_stop": False,
    }
    cfg.project_dir = tmp_path / "other"
    assert owner_client.get(url).json()["registration"] == "different_project"
    assert (
        owner_client.post("/api/cloud/connector/enable", headers=headers, json={}).status_code
        == 409
    )
    assert not (root / "connector-enabled.json").exists()
    assert str(board) not in owner_client.get(url).text


@pytest.mark.parametrize(
    ("scheduled", "run_state", "state", "can_start", "can_stop"),
    [
        ("Off", None, "off", True, False),
        ("Scheduled (connection unverified)", "Running", "scheduled", False, True),
        ("Scheduled (connection unverified)", "Ready", "unavailable", False, True),
        ("Configured (task unverified)", None, "unavailable", False, True),
        ("Unavailable", None, "unavailable", False, False),
    ],
)
def test_windows_connector_recovery_status_never_claims_connected(
    owner_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    scheduled: str,
    run_state: str | None,
    state: str,
    can_start: bool,
    can_stop: bool,
) -> None:
    from kicad_mcp import cloud_windows_task_scheduler
    from kicad_mcp.services.connector_lifecycle import ConnectorLifecycleManager

    monkeypatch.setattr(owner_routes, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(owner_routes, "_windows_registration_state", lambda _: "registered")
    monkeypatch.setattr(cloud_windows_task_scheduler, "scheduler_state", lambda: scheduled)
    monkeypatch.setattr(cloud_windows_task_scheduler, "task_run_state", lambda: run_state)
    owner_client.app.state.owner_services = SimpleNamespace(
        connector=ConnectorLifecycleManager(tmp_path / "registry")
    )
    owner_headers(owner_client)
    assert owner_client.get("/api/cloud/connector/status").json() == {
        "registration": "registered",
        "state": state,
        "can_start": can_start,
        "can_stop": can_stop,
    }


def test_windows_registration_uses_verified_origin_folder_and_stem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from kicad_mcp import cloud_windows_connector, cloud_windows_local_selection

    folder = tmp_path / "board"
    folder.mkdir()
    (folder / "board.kicad_pro").write_text("{}", encoding="utf-8")
    project = SimpleNamespace(origin=owner_routes.DEFAULT_CLOUD_ORIGIN)
    selection = SimpleNamespace(directory=folder, filename_stem="board")
    monkeypatch.setattr(cloud_windows_connector, "selected_project", lambda: None)
    assert owner_routes._windows_registration_state(folder) == "not_registered"
    monkeypatch.setattr(cloud_windows_connector, "selected_project", lambda: project)
    monkeypatch.setattr(
        cloud_windows_local_selection, "inspect_owner_selected_project", lambda _: selection
    )
    assert owner_routes._windows_registration_state(folder) == "registered"
    assert owner_routes._windows_registration_state(None) == "different_project"
    assert owner_routes._windows_registration_state(tmp_path) == "different_project"
    selection.filename_stem = "other"
    assert owner_routes._windows_registration_state(folder) == "different_project"
    project.origin = "https://different.example"
    assert owner_routes._windows_registration_state(folder) == "needs_attention"


def test_status_failure_does_not_offer_pair_or_start(
    owner_client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    monkeypatch.setattr(owner_routes, "os", SimpleNamespace(name="posix"))
    manager = SimpleNamespace(registration_state=Mock(side_effect=OSError("private registry")))
    owner_client.app.state.owner_services = SimpleNamespace(connector=manager)
    owner_headers(owner_client)
    response = owner_client.get("/api/cloud/connector/status")
    assert response.json() == {
        "registration": "needs_attention",
        "state": "unavailable",
        "can_start": False,
        "can_stop": False,
    }
    assert str(tmp_path) not in response.text and "private registry" not in response.text
