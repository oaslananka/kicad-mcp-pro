"""Playwright E2E tests for the SPA dashboard.

These tests serve the embedded DASHBOARD_HTML via a stdlib HTTP server and mock
all API calls with deterministic data, allowing the SPA JavaScript to render
without a running KiCad MCP server.

Usage:
    E2E=1 pytest tests/e2e/test_web_dashboard.py --headed   # interactive
    E2E=1 pytest tests/e2e/test_web_dashboard.py              # headless (CI)
"""

from __future__ import annotations

import json
import os
import secrets
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Page, Route

from kicad_mcp import __version__
from kicad_mcp.web.dashboard import DASHBOARD_HTML  # type: ignore[attr-defined]

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not os.environ.get("E2E"),
        reason="E2E tests require E2E=1 environment variable",
    ),
]

# ── Mock API Data ──

MOCK_STATUS: dict[str, Any] = {
    "server": {
        "profile": "default",
        "operating_mode": "proxy",
        "transport": "http",
        "host": "127.0.0.1",
        "port": 9090,
    },
    "kicad": {
        "cli_path": "/usr/bin/kicad-cli",
        "version": "8.0.0",
        "ipc_status": "connected",
    },
    "project": {
        "dir": "/home/user/project",
        "pcb": "project.kicad_pcb",
        "sch": "project.kicad_sch",
    },
    "health": {
        "ok": True,
        "status": "healthy",
        "checks": [
            {"name": "KiCad CLI", "status": "ok", "message": "Found"},
            {"name": "IPC Connection", "status": "ok", "message": "Connected"},
        ],
    },
    "timestamp": "2026-06-07T12:00:00Z",
}

MOCK_METRICS: dict[str, Any] = {
    "total_calls": 142,
    "total_errors": 3,
    "call_counts": {"pcb_get_footprints_ok": 42, "sch_get_symbols_ok": 100},
    "latencies": {"p50_ms": 12.5, "p95_ms": 45.0, "p99_ms": 120.0},
    "tool_counts": 87,
    "uptime_seconds": 3600,
    "uptime_human": "1h 0m 0s",
}

MOCK_HEALTH: dict[str, Any] = {
    "ok": True,
    "status": "healthy",
    "version": __version__,
    "uptime": 3600,
}

MOCK_TOOLS: dict[str, Any] = {
    "tools": [
        {
            "name": "pcb_get_footprints",
            "description": "List board footprints",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "page": {"type": "integer", "description": "Page number"},
                    "page_size": {
                        "type": "integer",
                        "description": "Items per page",
                    },
                },
            },
            "annotations": ["read"],
        },
        {
            "name": "sch_add_component",
            "description": "Add a schematic component",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "library": {"type": "string", "description": "Library name"},
                    "symbol_name": {
                        "type": "string",
                        "description": "Symbol name",
                    },
                },
            },
            "annotations": ["write"],
        },
    ],
    "count": 2,
}

MOCK_CONFIG: dict[str, Any] = {
    "kicad_path": "/usr/bin/kicad-cli",
    "transport": "http",
    "host": "127.0.0.1",
    "port": 9090,
    "profile": "default",
    "log_level": "INFO",
    "operating_mode": "write",
}

MOCK_ARTIFACTS: dict[str, Any] = {
    "artifacts": [
        {
            "session_id": "sess-1",
            "target_path": "/project/test.kicad_sch",
            "sheet_path": "/project/test.kicad_sch",
            "png_path": None,
            "svg_path": "/project/output/schematic-renders/live-preview-test.svg",
            "timestamp": 1783527664.0,
        }
    ]
}

MOCK_CONFIG_EXPORT: dict[str, str] = {
    "config": (
        "{\n"
        '  "mcpServers": {\n'
        '    "kicad-mcp": {\n'
        '      "command": "uv",\n'
        '      "args": ["run", "kicad-mcp", "run"]\n'
        "    }\n"
        "  }\n"
        "}"
    ),
    "format": "json",
}

MOCK_SAVE_RESPONSE: dict[str, str] = {
    "status": "ok",
    "message": "Settings saved. Some changes require a restart.",
}

MOCK_SERVER_RESTART: dict[str, str] = {"message": "Restart initiated..."}


# ── HTTP Server Fixture ──


class _DashboardHandler(BaseHTTPRequestHandler):
    """Serves DASHBOARD_HTML at / and /api/dashboard."""

    def do_GET(self) -> None:
        if urlsplit(self.path).path in ("/", "/ui", "/ui/", "/api/dashboard"):
            html = DASHBOARD_HTML
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"Not found")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002, ANN401
        pass  # silence HTTP server logs


@pytest.fixture(scope="session")
def dashboard_url() -> Iterator[str]:
    """Start a local HTTP server serving the SPA dashboard HTML.

    Yields the base URL (e.g. http://127.0.0.1:port).
    """
    server = HTTPServer(("127.0.0.1", 0), _DashboardHandler)
    port: int = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


# ── API Route Mock Fixture ──


@pytest.fixture(autouse=True)
def mock_api(page: Page) -> Iterator[None]:
    """Register route handlers that mock all API endpoints."""

    def _handle(route: Route) -> None:
        url = route.request.url
        method = route.request.method

        if "/api/status" in url and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(MOCK_STATUS),
            )
        elif "/api/owner/session" in url and method == "GET":
            route.fulfill(json={"csrf_token": secrets.token_urlsafe(24)})
        elif "/api/cloud/connector/status" in url and method == "GET":
            route.fulfill(
                json={
                    "registration": "not_registered",
                    "state": "off",
                    "can_start": False,
                    "can_stop": False,
                }
            )
        elif "/api/experience" in url and method == "GET":
            route.fulfill(json={"project": {"path": MOCK_STATUS["project"]["dir"], "valid": True}})
        elif "/api/metrics" in url and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(MOCK_METRICS),
            )
        elif "/api/health" in url and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(MOCK_HEALTH),
            )
        elif "/api/tools" in url and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(MOCK_TOOLS),
            )
        elif "/api/artifacts/schematic" in url and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(MOCK_ARTIFACTS),
            )
        elif "/api/artifacts/file" in url and method == "GET":
            route.fulfill(
                status=200,
                content_type="image/svg+xml",
                body="<svg xmlns='http://www.w3.org/2000/svg'></svg>",
            )
        elif "/api/config/export" in url and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(MOCK_CONFIG_EXPORT),
            )
        elif "/api/config" in url and method == "GET":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(MOCK_CONFIG),
            )
        elif "/api/config" in url and method == "POST":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(MOCK_SAVE_RESPONSE),
            )
        elif "/api/server/restart" in url and method == "POST":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps(MOCK_SERVER_RESTART),
            )
        elif "/api/server/shutdown" in url and method == "POST":
            route.fulfill(
                status=200,
                content_type="application/json",
                body=json.dumps({"message": "Shutdown initiated..."}),
            )
        elif "/api/logs/stream" in url:
            # SSE — single chunk with 2 log entries then close
            body = (
                "data: "
                + json.dumps(
                    {
                        "level": "INFO",
                        "timestamp": "2026-06-07T12:00:00Z",
                        "event": "Server started",
                    }
                )
                + "\n\n"
                + "data: "
                + json.dumps(
                    {
                        "level": "DEBUG",
                        "timestamp": "2026-06-07T12:00:01Z",
                        "event": "IPC connected",
                    }
                )
                + "\n\n"
            )
            route.fulfill(
                status=200,
                headers={
                    "Content-Type": "text/event-stream",
                    "Cache-Control": "no-cache",
                },
                body=body,
            )
        else:
            route.fulfill(
                status=404,
                content_type="application/json",
                body=json.dumps({"error": "Not found"}),
            )

    page.route("**/api/**", _handle)
    yield
    page.unroute("**/api/**")


# ── Tests ──


class TestDashboardSPA:
    """E2E tests for the SPA dashboard frontend."""

    def test_missing_windows_cli_health_layout_and_keyboard_nav(
        self, page: Page, dashboard_url: str
    ) -> None:
        """Long installation paths must wrap without overlap on narrow screens."""
        page.goto(dashboard_url)
        page.wait_for_selector("#health-checks .row")
        page.evaluate(
            """() => {
                const root = document.querySelector('#health-checks');
                const row = document.createElement('div');
                row.className = 'row';
                const label = document.createElement('span');
                label.className = 'label';
                label.textContent = 'kicad_cli';
                const value = document.createElement('span');
                value.className = 'value warn';
                value.textContent = (
                    'kicad-cli was not found at '
                    + String.raw`C:\\Program Files\\KiCad\\11.0\\bin\\kicad-cli.exe`
                );
                row.append(label, value);
                root.replaceChildren(row);
            }"""
        )
        for width in (1200, 900, 390):
            page.set_viewport_size({"width": width, "height": 820})
            measures = page.evaluate(
                """() => {
                    const card = document.querySelector('#health-checks').closest('.card');
                    const label = card.querySelector('#health-checks .label');
                    const value = card.querySelector('#health-checks .value');
                    return {
                        cardOverflow: card.scrollWidth - card.clientWidth,
                        messageOverflow: value.scrollWidth - value.clientWidth,
                        labelBottom: label.getBoundingClientRect().bottom,
                        messageTop: value.getBoundingClientRect().top,
                    };
                }"""
            )
            assert measures["cardOverflow"] <= 1
            assert measures["messageOverflow"] <= 1
            assert measures["labelBottom"] < measures["messageTop"]

        settings = page.locator('button[data-view="settings"]')
        settings.focus()
        settings.press("Enter")
        page.wait_for_function(
            "() => document.querySelector('#view-settings').classList.contains('active')"
        )

    def test_tablist_keyboard_navigation(self, page: Page, dashboard_url: str) -> None:
        """The tab list must provide accessible keyboard navigation on both layouts."""
        page.set_viewport_size({"width": 1200, "height": 820})
        page.goto(dashboard_url)
        tabs = page.get_by_role("tablist", name="Dashboard views")
        dashboard = tabs.get_by_role("tab", name="Workspace overview dashboard")
        tools = tabs.get_by_role("tab", name="MCP tools catalog and schemas")
        setup = tabs.get_by_role("tab", name="Connect an AI client setup wizard")
        settings = tabs.get_by_role("tab", name="Configuration settings and maintenance")
        assert tabs.get_attribute("aria-orientation") == "vertical"
        assert dashboard.get_attribute("tabindex") == "0"
        assert tools.get_attribute("tabindex") == "-1"
        dashboard.focus()
        dashboard.press("ArrowDown")
        page.wait_for_function("() => location.hash === '#tools-catalog'")
        assert tools.evaluate("el => el === document.activeElement")
        assert tools.get_attribute("aria-selected") == "true"
        assert page.locator("#view-tools-catalog").get_attribute("role") == "tabpanel"
        panel = page.locator("#view-tools-catalog")
        assert panel.get_attribute("aria-labelledby") == tools.get_attribute("id")
        tools.press("Home")
        page.wait_for_function("() => location.hash === '#setup-wizard'")
        assert setup.evaluate("el => el === document.activeElement")
        setup.press("ArrowUp")
        page.wait_for_function("() => location.hash === '#settings'")
        assert settings.evaluate("el => el === document.activeElement")
        page.set_viewport_size({"width": 390, "height": 820})
        page.wait_for_function(
            "() => document.querySelector('[role=tablist]')"
            ".getAttribute('aria-orientation') === 'horizontal'"
        )
        settings.press("ArrowRight")
        page.wait_for_function("() => location.hash === '#setup-wizard'")
        assert setup.evaluate("el => el === document.activeElement")
        setup.press("End")
        page.wait_for_function("() => location.hash === '#settings'")
        assert settings.evaluate("el => el === document.activeElement")
        assert tabs.locator('[tabindex="0"]').count() == 1

    def test_browser_support_link_navigates(self, page: Page, dashboard_url: str) -> None:
        """The browser dashboard opens support links with regular navigation."""
        destination = "https://github.com/sponsors/oaslananka"
        page.context.route(
            destination,
            lambda route: route.fulfill(
                status=200, content_type="text/html", body="<p>Browser launched</p>"
            ),
        )
        page.goto(dashboard_url)
        with page.expect_popup() as popup_info:
            page.locator("a.nav-support.github").click()
        popup = popup_info.value
        popup.wait_for_url(destination)
        assert popup.get_by_text("Browser launched").is_visible()
        assert page.url.startswith(dashboard_url)
        popup.close()

    @pytest.mark.parametrize(
        ("width", "height"),
        [(360, 740), (560, 780), (768, 800), (769, 700), (900, 650), (1024, 768), (1200, 800)],
    )
    def test_responsive_dashboard_views_have_no_horizontal_clipping(
        self, page: Page, dashboard_url: str, width: int, height: int
    ) -> None:
        """Actual rendered layout must fit compact and native window widths."""
        page.set_viewport_size({"width": width, "height": height})
        page.goto(dashboard_url)
        violations = []
        for view in ("dashboard", "setup-wizard", "tools-catalog", "settings"):
            page.evaluate("(v) => { window.location.hash = '#' + v }", view)
            page.wait_for_function(
                "(v) => document.querySelector('#view-' + v)?.classList.contains('active')",
                arg=view,
            )
            metrics = page.evaluate(
                """() => {
                    const main = document.querySelector('#mainContent');
                    const active = document.querySelector('.view.active');
                    const clip = active.getBoundingClientRect();
                    return {
                        viewport: innerWidth,
                        document: document.documentElement.scrollWidth,
                        mainWidth: main.clientWidth,
                        mainScroll: main.scrollWidth,
                        viewRight: clip.right,
                    };
                }"""
            )
            if (
                metrics["document"] > width + 2
                or metrics["mainScroll"] > metrics["mainWidth"] + 2
                or metrics["viewRight"] > width + 2
            ):
                violations.append((view, metrics))
        assert not violations, f"Viewport {width}x{height} clips content: {violations}"

    def test_short_browser_sidebar_support_is_scrollable(
        self, page: Page, dashboard_url: str
    ) -> None:
        """At a compact browser height, support links must remain reachable."""
        page.set_viewport_size({"width": 1200, "height": 600})
        page.goto(dashboard_url)
        page.locator(".sidebar").evaluate(
            "(element) => { element.scrollTop = element.scrollHeight }"
        )
        link = page.get_by_role("link", name="Support KiCad MCP Pro through Buy me a coffee")
        bounds = link.bounding_box()
        assert bounds is not None
        assert 0 <= bounds["y"] < 600
        assert bounds["y"] + bounds["height"] <= 600
        assert (
            page.locator(".sidebar").evaluate("(element) => getComputedStyle(element).overflowY")
            == "auto"
        )

    def test_empty_workspace_is_not_a_selected_project(
        self, page: Page, dashboard_url: str
    ) -> None:
        """An existing empty folder is not a KiCad project or eligible for pairing."""
        path = "/home/user/empty"
        actions: list[str] = []

        project = {"path": path, "valid": False}

        def experience(route: Route) -> None:
            route.fulfill(json={"project": project})

        def select_project(route: Route) -> None:
            project.update(path=route.request.post_data_json["project_dir"], valid=True)
            route.fulfill(json={"applied": ["project_dir"]})

        def pair(route: Route) -> None:
            actions.append("pair")
            route.fulfill(status=400, json={"error": "Invalid project"})

        page.route(
            "**/api/status",
            lambda route: route.fulfill(
                json={**MOCK_STATUS, "project": {"dir": path, "pcb": None, "sch": None}}
            ),
        )
        page.route(
            "**/api/owner/session",
            lambda route: route.fulfill(json={"csrf_token": secrets.token_urlsafe(24)}),
        )
        page.route("**/api/experience", experience)
        page.route("**/api/owner/project/select", select_project)
        page.route("**/api/cloud/setup/start", pair)
        page.goto(dashboard_url)
        page.get_by_text(
            "No KiCad project (.kicad_pro) found in this folder", exact=False
        ).wait_for(timeout=5000)
        assert "gp-ok" not in (page.locator("#gpProjectState").get_attribute("class") or "")
        page.locator("#gpCloudPair").click()
        page.get_by_text(
            "Choose a valid local KiCad project before pairing", exact=False
        ).wait_for()
        assert actions == []
        page.locator("#gpProjectPath").fill("/home/user/valid")
        page.locator("#gpSaveProject").click()
        page.get_by_text("Selected locally: /home/user/valid", exact=False).wait_for()
        assert "Pair only if needed" in page.locator("#gpCloudState").inner_text()
        assert actions == []

    @pytest.mark.parametrize("width", [1440, 390])
    def test_remembered_project_requires_explicit_selection(
        self, page: Page, dashboard_url: str, width: int
    ) -> None:
        page.set_viewport_size({"width": width, "height": 900})
        previous = "/home/user/previous board"
        project = None
        actions: list[str] = []

        def experience(route: Route) -> None:
            route.fulfill(json={"project": project, "recent_project": previous})

        def select(route: Route) -> None:
            nonlocal project
            actions.append("select")
            assert route.request.post_data_json == {"project_dir": previous}
            project = {"path": previous, "valid": True}
            route.fulfill(json={"applied": ["project_dir"], "recent_project_saved": True})

        def cloud(route: Route) -> None:
            if route.request.method == "GET":
                route.fulfill(
                    json={
                        "registration": "not_registered",
                        "state": "off",
                        "can_start": False,
                        "can_stop": False,
                    }
                )
            else:
                actions.append("cloud mutation")
                route.fulfill(status=409, json={"error": "Unexpected mutation"})

        page.route("**/api/experience", experience)
        page.route("**/api/owner/project/select", select)
        page.route("**/api/cloud/**", cloud)
        page.goto(dashboard_url)
        page.get_by_text("Previous project remembered.", exact=False).wait_for()
        assert page.locator("#gpProjectPath").input_value() == previous
        assert "gp-ok" not in (page.locator("#gpProjectState").get_attribute("class") or "")
        assert actions == []
        page.locator("#gpCloudPair").click()
        page.get_by_text(
            "Choose a valid local KiCad project before pairing", exact=False
        ).wait_for()
        assert actions == []
        page.locator("#gpSaveProject").click()
        page.get_by_text(f"Selected locally: {previous}", exact=False).wait_for()
        assert actions == ["select"]
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    def test_golden_path_project_ai_cloud_never_claims_unverified_access(
        self, page: Page, dashboard_url: str
    ) -> None:
        """New users select a project and review permissions without a terminal."""
        actions: list[str] = []
        state = {"project": "/home/user/project", "cloud_checks": 0, "connector": "off"}
        link = "https://kicad-mcp-pro.oaslananka.dev/devices/pairing#challenge=sample&code=REVIEW"

        def owner_api(route: Route) -> None:
            path = urlsplit(route.request.url).path
            method = route.request.method
            if path == "/api/owner/session":
                payload = {"csrf_token": secrets.token_urlsafe(24)}
            elif path == "/api/owner/project/select" and method == "POST":
                state["project"] = route.request.post_data_json["project_dir"]
                actions.append("project")
                payload = {"applied": ["project_dir"]}
            elif path.endswith("/client-config/preview/claude-desktop"):
                payload = {
                    "client": "claude-desktop",
                    "action": "add",
                    "confirmation": "preview1",
                    "other_entries": 2,
                    "config_path": "existing-user-settings.json",
                }
            elif path.endswith("/client-config/apply/claude-desktop"):
                actions.append("client")
                payload = {"ok": True, "message": "Settings saved"}
            else:
                route.fulfill(
                    status=404,
                    content_type="application/json",
                    body='{"error":"Unexpected request"}',
                )
                return
            route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))

        def status(route: Route) -> None:
            payload = {**MOCK_STATUS, "project": {"dir": state["project"]}}
            route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))

        def cloud_api(route: Route) -> None:
            path = urlsplit(route.request.url).path
            if path == "/api/cloud/connector/status":
                paired = state["cloud_checks"] >= 2
                payload = {
                    "registration": "registered" if paired else "not_registered",
                    "state": state["connector"],
                    "can_start": paired and state["connector"] == "off",
                    "can_stop": state["connector"] != "off",
                }
            elif path == "/api/cloud/setup/start":
                actions.append("pair-request")
                payload = {
                    "ok": True,
                    "session_id": "mock-1",
                    "status": "pairing_pending",
                    "approval_url": None,
                    "user_code": None,
                }
            elif path == "/api/cloud/setup/status":
                state["cloud_checks"] += 1
                payload = {
                    "status": (
                        "pairing_pending" if state["cloud_checks"] == 1 else "project_registered"
                    ),
                    "step": (
                        "device_pairing_pending" if state["cloud_checks"] == 1 else "complete"
                    ),
                    "approval_url": link,
                    "user_code": "REVIEW",
                }
            elif path == "/api/cloud/connector/enable":
                actions.append("connector")
                state["connector"] = "connecting"
                payload = {"ok": True, "status": "started"}
            else:
                route.fulfill(
                    status=404,
                    content_type="application/json",
                    body='{"error":"Unexpected request"}',
                )
                return
            route.fulfill(status=200, content_type="application/json", body=json.dumps(payload))

        page.route("**/api/owner/**", owner_api)
        page.route("**/api/status", status)
        page.route(
            "**/api/experience",
            lambda route: route.fulfill(
                json={"project": {"path": state["project"], "valid": True}}
            ),
        )
        page.route("**/api/cloud/**", cloud_api)
        page.goto(dashboard_url)
        page.locator("#gpProjectPath").fill("/home/user/new-project")
        page.locator("#gpSaveProject").click()
        page.get_by_text("Selected locally: /home/user/new-project").wait_for()
        assert actions == ["project"]

        page.locator("#gpAiPreview").click()
        page.locator("#gpAiApply").wait_for(state="visible")
        assert actions == ["project"]  # Nothing was written on preview.
        page.locator("#gpAiApply").click()
        page.get_by_text("Settings saved. Open your AI app", exact=False).wait_for()
        assert "client" in actions
        assert "verify its actual MCP connection" in page.locator("#gpAiReview").inner_text()

        page.locator("#gpCloudPair").click()
        page.locator("#gpApprovalLink").wait_for(state="visible")
        assert page.locator("#gpApprovalLink").get_attribute("href") == link
        assert "connector" not in actions
        page.evaluate("gpCheckPairing()")
        page.locator("#gpEnableConnector").wait_for(state="visible")
        assert "Device and project registered" in page.locator("#gpCloudState").inner_text()
        page.locator("#gpEnableConnector").click()
        page.get_by_text("Cloud access is NOT verified", exact=False).wait_for()
        assert actions == ["project", "client", "pair-request", "connector"]

    @pytest.mark.parametrize("width", [1440, 390])
    def test_returning_cloud_connector_retries_without_pairing(
        self, page: Page, dashboard_url: str, width: int
    ) -> None:
        page.set_viewport_size({"width": width, "height": 900})
        state = {"registration": "registered", "state": "off", "can_start": True, "can_stop": False}
        actions: list[str] = []

        def cloud(route: Route) -> None:
            path = urlsplit(route.request.url).path
            if path.endswith("/status"):
                route.fulfill(json=state)
                return
            actions.append(path)
            if path.endswith("/enable"):
                state.update(state="connecting", can_start=False, can_stop=True)
                route.fulfill(json={"ok": True, "status": "started"})
            elif path.endswith("/disable"):
                state.update(state="off", can_start=True, can_stop=False)
                route.fulfill(json={"ok": True, "status": "disabled"})
            else:
                route.fulfill(status=409, json={"error": "Unexpected pairing or mutation"})

        page.route("**/api/cloud/**", cloud)
        page.goto(dashboard_url)
        start = page.locator("#gpEnableConnector")
        stop = page.locator("#gpDisableConnector")
        message = page.locator("#gpCloudState")
        start.wait_for(state="visible")
        assert not page.locator("#gpCloudPair").is_visible()
        assert actions == []
        start.click()
        page.get_by_text("Waiting for a verified connection", exact=False).wait_for()
        assert "connected." not in message.inner_text().lower()
        state.update(state="connected")
        page.get_by_text("Local Connector connected.", exact=False).wait_for(timeout=10000)
        assert "Cloud access is NOT verified" in message.inner_text()
        state.update(state="unavailable", can_start=True, can_stop=False)
        page.get_by_role("button", name="Retry connection", exact=False).wait_for(timeout=10000)
        assert not page.locator("#gpCloudPair").is_visible()
        start.click()
        stop.wait_for(state="visible")
        page.reload()
        stop.wait_for(state="visible")
        assert not page.locator("#gpCloudPair").is_visible()
        assert not start.is_visible()
        stop.click()
        start.wait_for(state="visible")
        state.update(registration="different_project", state="off", can_start=False, can_stop=False)
        page.locator("#gpRefreshConnector").click()
        page.get_by_text("A different Cloud project is registered locally", exact=False).wait_for()
        assert not start.is_visible()
        assert not page.locator("#gpCloudPair").is_visible()
        assert actions == [
            "/api/cloud/connector/enable",
            "/api/cloud/connector/enable",
            "/api/cloud/connector/disable",
        ]
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    def test_local_first_choice_and_downloadable_client_config(
        self, page: Page, dashboard_url: str
    ) -> None:
        """A first-time user can navigate and download an AI config without a CLI."""
        page.goto(dashboard_url)
        assert page.locator(".gp-card").count() == 3
        assert page.get_by_role("button", name="Focus project selection field").is_visible()
        assert page.get_by_role(
            "button", name="Pair this computer and project with Cloud"
        ).is_visible()
        assert "not been verified" in page.locator("#gpCloudState").inner_text()
        assert page.locator('button[data-view="setup-wizard"]').count() == 1
        assert page.locator('button[data-view="setup-wizard"]').inner_text() == "Connect an AI"
        assert not page.locator(".advanced-controls").get_attribute("open")
        page.get_by_role("button", name="Open advanced local AI setup wizard").click()
        page.wait_for_selector("#view-setup-wizard:visible")
        page.evaluate("wizardStep = 3; renderWizardStep(3)")
        assert page.locator("#wizClient").input_value() == "claude-desktop"
        with page.expect_download() as transfer:
            page.get_by_role("button", name="Download configuration snippet file").click()
        received = transfer.value
        assert received.suggested_filename == "kicad-mcp-pro-claude-desktop-snippet.json"
        assert "Review and merge" in (page.locator("#wizardMsg").inner_text())

    def test_spa_loads(self, page: Page, dashboard_url: str) -> None:
        """The SPA loads and shows the dashboard view by default."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        assert page.text_content("#navVersion") == f"v{__version__}"
        assert page.is_visible("#view-dashboard")
        classes = page.get_attribute("#view-dashboard", "class") or ""
        assert "active" in classes

    def test_navigation_switches_views(self, page: Page, dashboard_url: str) -> None:
        """Navigating between views works via hash changes."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")

        views = ["log-viewer", "tools-catalog", "preview", "settings", "setup-wizard"]
        for view in views:
            page.evaluate(f'window.location.hash = "#{view}"')
            page.wait_for_selector(f"#view-{view}", timeout=3000)
            assert page.is_visible(f"#view-{view}")
            classes = page.get_attribute(f"#view-{view}", "class") or ""
            assert "active" in classes, f"view {view} should be active"

    def test_dashboard_shows_status_cards(self, page: Page, dashboard_url: str) -> None:
        """Dashboard view displays server, KiCad, project, and health info."""
        page.goto(dashboard_url)
        # Wait for refreshStatus to populate fields
        page.wait_for_function(
            '() => document.getElementById("s-profile").textContent !== "-"',
            timeout=5000,
        )

        assert page.text_content("#s-profile") == "default"
        assert page.text_content("#s-mode") == "proxy"
        assert page.text_content("#s-transport") == "http"
        assert page.text_content("#s-host") == "127.0.0.1"
        assert page.text_content("#s-port") == "9090"
        assert page.text_content("#k-cli") == "/usr/bin/kicad-cli"
        assert page.text_content("#k-version") == "8.0.0"
        assert page.text_content("#k-ipc") == "connected"
        assert page.text_content("#p-dir") == "/home/user/project"
        assert page.text_content("#p-pcb") == "project.kicad_pcb"
        assert page.text_content("#p-sch") == "project.kicad_sch"
        assert page.text_content("#health-overall") == "healthy"

    def test_dashboard_shows_uptime(self, page: Page, dashboard_url: str) -> None:
        """Uptime is fetched from metrics and displayed."""
        page.goto(dashboard_url)
        page.wait_for_function(
            '() => document.getElementById("s-uptime").textContent !== "-"',
            timeout=5000,
        )
        assert page.text_content("#s-uptime") == "1h 0m 0s"

    def test_dashboard_shows_health_checks(self, page: Page, dashboard_url: str) -> None:
        """Health checks are rendered inside the health card."""
        page.goto(dashboard_url)
        page.wait_for_function(
            '() => document.getElementById("health-overall").textContent !== "-"',
            timeout=5000,
        )
        health_checks = page.text_content("#health-checks") or ""
        assert "KiCad CLI" in health_checks
        assert "IPC Connection" in health_checks

    def test_nav_status_indicator(self, page: Page, dashboard_url: str) -> None:
        """Sidebar status dot and text reflect server health."""
        page.goto(dashboard_url)
        page.wait_for_function(
            '() => document.getElementById("navStatusText").textContent !== "Checking..."',
            timeout=5000,
        )
        assert page.text_content("#navStatusText") == "healthy"
        sd_class = page.get_attribute("#navStatusDot", "class") or ""
        assert "ok" in sd_class

    def test_log_viewer_receives_lines(self, page: Page, dashboard_url: str) -> None:
        """Log viewer shows SSE log lines after navigation."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#log-viewer"')
        page.wait_for_selector("#view-log-viewer")

        # Wait for log lines from SSE mock
        page.wait_for_function(
            '() => document.querySelectorAll("#log-container .line").length >= 2',
            timeout=5000,
        )
        lines = page.query_selector_all("#log-container .line")
        assert len(lines) >= 2

        # Navigation sidebar item should be active
        nav_class = page.get_attribute('[data-view="log-viewer"]', "class") or ""
        assert "active" in nav_class

    def test_log_viewer_filter_buttons(self, page: Page, dashboard_url: str) -> None:
        """Log viewer filter buttons toggle active state."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#log-viewer"')
        page.wait_for_selector("#view-log-viewer")

        # Click Debug filter
        page.click('button[data-level="debug"]')
        debug_btn = page.query_selector('button[data-level="debug"]')
        assert debug_btn is not None
        assert "active" in (debug_btn.get_attribute("class") or "")

        # Click Info filter
        page.click('button[data-level="info"]')
        info_btn = page.query_selector('button[data-level="info"]')
        assert info_btn is not None
        assert "active" in (info_btn.get_attribute("class") or "")

    def test_log_viewer_clear(self, page: Page, dashboard_url: str) -> None:
        """Clear button empties the log container."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#log-viewer"')
        page.wait_for_selector("#view-log-viewer")
        page.wait_for_timeout(1000)

        page.click("button:has-text('Clear')")
        log_html = page.inner_html("#log-container") or ""
        assert log_html == "" or "Server started" not in log_html

    def test_tools_catalog_loads_tools(self, page: Page, dashboard_url: str) -> None:
        """Tools catalog fetches and renders tool cards."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#tools-catalog"')
        page.wait_for_selector("#view-tools-catalog")

        # Wait for tool cards to render
        page.wait_for_selector("#toolGrid .tool-card", timeout=5000)
        cards = page.query_selector_all("#toolGrid .tool-card")
        assert len(cards) == 2

        # Tool names should be visible
        grid_text = page.text_content("#toolGrid") or ""
        assert "pcb_get_footprints" in grid_text
        assert "sch_add_component" in grid_text

    def test_tools_catalog_search_filters(self, page: Page, dashboard_url: str) -> None:
        """Search input filters tool cards by name/keyword."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#tools-catalog"')
        page.wait_for_selector("#view-tools-catalog")
        page.wait_for_selector("#toolGrid .tool-card", timeout=5000)

        # Search for "footprint"
        page.fill("#toolSearch", "footprint")
        page.wait_for_timeout(500)

        cards_after = page.query_selector_all("#toolGrid .tool-card")
        assert len(cards_after) == 1
        card_text = page.text_content("#toolGrid") or ""
        assert "pcb_get_footprints" in card_text
        assert "sch_add_component" not in card_text

    def test_tools_catalog_clear_search(self, page: Page, dashboard_url: str) -> None:
        """Clearing search restores all tools."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#tools-catalog"')
        page.wait_for_selector("#view-tools-catalog")
        page.wait_for_selector("#toolGrid .tool-card", timeout=5000)

        page.fill("#toolSearch", "footprint")
        page.wait_for_timeout(500)

        page.fill("#toolSearch", "")
        page.wait_for_timeout(500)

        cards = page.query_selector_all("#toolGrid .tool-card")
        assert len(cards) == 2

    def test_tools_catalog_shows_tool_count(self, page: Page, dashboard_url: str) -> None:
        """Tools count is displayed after loading."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#tools-catalog"')
        page.wait_for_selector("#view-tools-catalog")
        page.wait_for_selector("#toolGrid .tool-card", timeout=5000)

        count_text = page.text_content("#tools-count") or ""
        assert "2 tools" in count_text

    def test_settings_form_loads_data(self, page: Page, dashboard_url: str) -> None:
        """Settings form is populated with config data."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#settings"')
        page.wait_for_selector("#view-settings")

        # Wait for config to load
        page.wait_for_function(
            '() => document.getElementById("cfg-kicad_path").value !== ""',
            timeout=5000,
        )

        assert page.input_value("#cfg-kicad_path") == "/usr/bin/kicad-cli"
        assert page.input_value("#cfg-transport") == "http"
        assert page.input_value("#cfg-host") == "127.0.0.1"
        assert page.input_value("#cfg-port") == "9090"
        assert page.input_value("#cfg-profile") == "default"
        assert page.input_value("#cfg-log_level") == "INFO"
        assert page.input_value("#cfg-operating_mode") == "write"

    def test_preview_tab_shows_artifact(self, page: Page, dashboard_url: str) -> None:
        """Preview tab lists schematic render artifacts with a timestamp."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#preview"')
        page.wait_for_selector("#view-preview")

        page.wait_for_function(
            '() => document.getElementById("previewGrid").children.length > 0',
            timeout=5000,
        )
        assert page.is_visible("#previewGrid img")
        assert page.get_attribute("#previewGrid img", "src") == (
            "/api/artifacts/file?path=%2Fproject%2Foutput%2Fschematic-renders%2F"
            "live-preview-test.svg"
        )
        card_text = page.text_content("#previewGrid") or ""
        assert "/project/test.kicad_sch" in card_text

    def test_settings_form_save(self, page: Page, dashboard_url: str) -> None:
        """Settings save triggers POST and shows success message."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#settings"')
        page.wait_for_selector("#view-settings")
        page.wait_for_function(
            '() => document.getElementById("cfg-kicad_path").value !== ""',
            timeout=5000,
        )

        # Change a value
        page.fill("#cfg-host", "0.0.0.0")  # noqa: S104

        # Submit
        page.click('button[type="submit"]')
        page.wait_for_selector("#settings-msg .msg", timeout=5000)
        msg_text = page.text_content("#settings-msg") or ""
        assert "saved" in msg_text.lower()

    def test_export_client_config_claude(self, page: Page, dashboard_url: str) -> None:
        """Export Claude Desktop config shows mcpServers snippet."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#settings"')
        page.wait_for_selector("#view-settings")

        page.click('button:has-text("Claude Desktop")')
        page.wait_for_selector("#export-result", timeout=5000)
        assert page.is_visible("#export-result")
        content = page.text_content("#export-result") or ""
        assert "mcpServers" in content
        assert "kicad-mcp" in content

    def test_export_client_config_cursor(self, page: Page, dashboard_url: str) -> None:
        """Export Cursor config button works."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#settings"')
        page.wait_for_selector("#view-settings")

        page.click('button:has-text("Cursor")')
        page.wait_for_selector("#export-result", timeout=5000)
        assert page.is_visible("#export-result")

    def test_setup_wizard_detection_step(self, page: Page, dashboard_url: str) -> None:
        """Setup wizard step 1 shows KiCad detection from /api/status."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#setup-wizard"')
        page.wait_for_selector("#view-setup-wizard")

        # Step 1: KiCad Detection
        page.wait_for_selector("#wizardBody", timeout=5000)

        # Wait for the fetch to complete and render KiCad info
        page.wait_for_function(
            '() => document.querySelector("#wizardBody .msg") !== null',
            timeout=5000,
        )
        body_text = page.text_content("#wizardBody") or ""
        assert "KiCad CLI found" in body_text
        assert "Version" in body_text
        assert "IPC Status" in body_text

    def test_wizard_browse_uses_owner_picker_and_preserves_choice_on_cancel(
        self, page: Page, dashboard_url: str
    ) -> None:
        """Both onboarding paths use a CSRF-confirmed local picker, not HTML file names."""
        csrf = secrets.token_urlsafe(24)
        picked = "C:/KiCad/Example Board"
        requests: list[str] = []

        def owner_api(route: Route) -> None:
            path = urlsplit(route.request.url).path
            if path == "/api/owner/session" and route.request.method == "GET":
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({"csrf_token": csrf}),
                )
                return
            if path == "/api/owner/project/browse" and route.request.method == "POST":
                assert route.request.headers.get("x-kicad-owner-csrf") == csrf
                assert route.request.post_data_json == {}
                requests.append("browse")
                if len(requests) == 1:
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps({"project_dir": picked}),
                    )
                else:
                    route.fulfill(
                        status=409,
                        content_type="application/json",
                        body=json.dumps({"error": "No folder selected"}),
                    )
                return
            route.fulfill(
                status=404,
                content_type="application/json",
                body='{"error":"Unexpected owner API request"}',
            )

        page.route("**/api/owner/**", owner_api)
        page.goto(dashboard_url)
        page.evaluate('window.location.hash = "#setup-wizard"')
        page.get_by_role("button", name="Go to next setup step", exact=True).click()
        field = page.locator("#wizProjectDir")
        field.wait_for(state="visible")
        page.get_by_role("button", name="Browse for project folder", exact=True).click()
        page.wait_for_function(
            '() => document.querySelector("#wizProjectDir").value === "C:/KiCad/Example Board"'
        )
        assert "Folder selected" in page.locator("#wizardMsg").inner_text()
        assert requests == ["browse"]

        # Cancelling a subsequent picker must not discard the owner's selection.
        page.get_by_role("button", name="Browse for project folder", exact=True).click()
        page.wait_for_function(
            '() => document.querySelector("#wizardMsg").textContent'
            '.includes("Folder selection canceled")'
        )
        assert field.input_value() == picked
        assert requests == ["browse", "browse"]
        assert page.locator("#wizTransport").count() == 0

    def test_setup_wizard_saves_project_before_export(
        self, page: Page, dashboard_url: str, tmp_path: Path
    ) -> None:
        """The chosen local folder must be saved before the next setup step."""
        project = str(tmp_path / "PCB Example")
        saved: list[dict[str, str]] = []

        def _handle_config(route: Route) -> None:
            if route.request.method == "POST":
                saved.append(route.request.post_data_json)
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body=json.dumps({"applied": ["project_dir"]}),
                )
            else:
                route.fulfill(status=200, content_type="application/json", body="{}")

        page.route("**/api/config", _handle_config)
        page.goto(dashboard_url)
        page.evaluate('window.location.hash = "#setup-wizard"')
        page.click('button:has-text("Next")')
        page.wait_for_selector("#wizProjectDir")
        page.fill("#wizProjectDir", project)
        page.click('button:has-text("Next")')
        page.wait_for_selector("#wizTransport")
        assert saved == [{"project_dir": project}]

    def test_setup_wizard_blocks_invalid_project_selection(
        self, page: Page, dashboard_url: str
    ) -> None:
        """A rejected project path must not advance to client setup."""

        def _reject_config(route: Route) -> None:
            if route.request.method == "POST":
                route.fulfill(
                    status=400,
                    content_type="application/json",
                    body=json.dumps({"error": "Project folder not found."}),
                )
            else:
                route.fulfill(status=200, content_type="application/json", body="{}")

        page.route("**/api/config", _reject_config)
        page.goto(dashboard_url)
        page.evaluate('window.location.hash = "#setup-wizard"')
        page.click('button:has-text("Next")')
        page.wait_for_selector("#wizProjectDir")
        page.fill("#wizProjectDir", "/missing/board")
        page.click('button:has-text("Next")')
        page.wait_for_function(
            '() => document.getElementById("wizardMsg").textContent.includes("Project folder")'
        )
        assert page.is_visible("#wizProjectDir")
        assert not page.is_visible("#wizTransport")

    def test_setup_wizard_transport_step(self, page: Page, dashboard_url: str) -> None:
        """Setup wizard step 2 shows transport selection."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#setup-wizard"')
        page.wait_for_selector("#view-setup-wizard")
        page.wait_for_selector("#wizardBody", timeout=5000)

        # Advance to step 2 (project), then step 3 (transport)
        page.click('button:has-text("Next")')
        page.wait_for_selector("#wizProjectDir", timeout=3000)
        page.click('button:has-text("Next")')
        page.wait_for_selector("#wizTransport", timeout=3000)
        assert page.is_visible("#wizTransport")
        assert page.is_visible("#wizHost")

    def test_setup_wizard_client_step(self, page: Page, dashboard_url: str) -> None:
        """Setup wizard step 3 shows client selection and preview."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#setup-wizard"')
        page.wait_for_selector("#view-setup-wizard")
        page.wait_for_selector("#wizardBody", timeout=5000)

        # Advance to step 2 (project)
        page.click('button:has-text("Next")')
        page.wait_for_selector("#wizProjectDir", timeout=3000)

        # Advance to step 3 (transport)
        page.click('button:has-text("Next")')
        page.wait_for_selector("#wizTransport", timeout=3000)

        # Advance to step 4 (client)
        page.click('button:has-text("Next")')
        page.wait_for_selector("#wizClient", timeout=3000)
        assert page.is_visible("#wizClient")

        # Click preview config
        page.click('button:has-text("Preview Config")')
        page.wait_for_selector("#wizConfigPreview", timeout=5000)
        assert page.is_visible("#wizConfigPreview")
        preview_text = page.text_content("#wizConfigPreview") or ""
        assert "mcpServers" in preview_text

    def test_setup_wizard_finish_step(self, page: Page, dashboard_url: str) -> None:
        """Setup wizard verifies local health without claiming an AI connection."""

        expected_saves = [
            {"project_dir": "/home/user/project"},
            {"transport": "streamable-http", "host": "127.0.0.1", "port": 9090},
        ]
        saves: list[dict[str, Any]] = []

        def save_config(route: Route) -> None:
            if route.request.method == "POST":
                payload = route.request.post_data_json
                assert len(saves) < len(expected_saves)
                assert payload == expected_saves[len(saves)]
                saves.append(payload)
                route.fulfill(json={"applied": list(payload)})
            else:
                route.fulfill(json=MOCK_CONFIG)

        page.route("**/api/config", save_config)
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#setup-wizard"')
        page.wait_for_selector("#view-setup-wizard")
        page.get_by_text("KiCad CLI found", exact=False).wait_for()
        next_step = page.get_by_role("button", name="Go to next setup step", exact=True)
        next_step.click()
        page.locator("#wizProjectDir").fill("/home/user/project")
        next_step.click()
        page.locator("#wizTransport").wait_for(state="visible")
        next_step.click()
        page.locator("#wizClient").wait_for(state="visible")
        next_step.click()
        page.get_by_role("button", name="Check local server health only", exact=True).click()
        page.wait_for_selector("#testResult.success", timeout=5000)
        result_text = page.text_content("#testResult") or ""
        assert "Local server: online" in result_text
        assert "This verifies the local server only" in result_text
        assert "make a real MCP request" in result_text
        page.get_by_role("button", name="Finish setup wizard and return to overview").click()
        page.locator("#view-dashboard").wait_for(state="visible")
        assert saves == expected_saves

    def test_setup_wizard_cancel(self, page: Page, dashboard_url: str) -> None:
        """Cancel button returns to dashboard."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#setup-wizard"')
        page.wait_for_selector("#view-setup-wizard")
        page.wait_for_selector("#wizardBody", timeout=5000)

        page.locator('#wizardNav button:has-text("Cancel")').click()
        page.wait_for_timeout(500)
        assert page.is_visible("#view-dashboard")

    def test_setup_wizard_back_navigation(self, page: Page, dashboard_url: str) -> None:
        """Back button navigates to previous wizard step."""
        page.goto(dashboard_url)
        page.wait_for_selector("#navVersion")
        page.evaluate('window.location.hash = "#setup-wizard"')
        page.wait_for_selector("#view-setup-wizard")
        page.wait_for_selector("#wizardBody", timeout=5000)

        # Step 1 -> 2
        page.click('button:has-text("Next")')
        page.wait_for_selector("#wizProjectDir", timeout=3000)

        # Step 2 -> back to 1
        page.click('button:has-text("Back")')
        page.wait_for_timeout(500)

        # Should show KiCad detection again (no more transport selector)
        assert not page.is_visible("#wizTransport")


@pytest.mark.parametrize("width", [1440, 390])
def test_workspace_appearance_switch_is_visible_and_persists(
    page: Page, dashboard_url: str, width: int
) -> None:
    page.set_viewport_size({"width": width, "height": 820})
    page.emulate_media(color_scheme="light", reduced_motion="reduce")
    page.goto(dashboard_url)
    root = page.locator("html")
    assert root.get_attribute("data-theme") == "dark"
    assert root.evaluate("(el) => getComputedStyle(el).colorScheme") == "dark"
    switch = page.get_by_role("group", name="Theme", exact=True)
    dark = switch.get_by_role("button", name="Dark", exact=True)
    light = switch.get_by_role("button", name="Light", exact=True)
    auto = switch.get_by_role("button", name="Auto", exact=True)
    assert dark.get_attribute("aria-pressed") == "true"
    bounds = switch.bounding_box()
    assert bounds is not None
    assert bounds["y"] >= 0 and bounds["y"] + bounds["height"] <= 240
    light.click()
    assert root.evaluate("(el) => getComputedStyle(el).colorScheme") == "light"
    page.reload()
    assert light.get_attribute("aria-pressed") == "true"
    auto.click()
    assert root.evaluate("(el) => getComputedStyle(el).colorScheme") == "light"
    page.emulate_media(color_scheme="dark")
    assert root.evaluate("(el) => getComputedStyle(el).colorScheme") == "dark"
    dark.click()
    page.reload()
    assert dark.get_attribute("aria-pressed") == "true"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


def test_workspace_appearance_uses_theme_tokens_in_diagnostics(
    page: Page, dashboard_url: str
) -> None:
    page.goto(dashboard_url)
    page.get_by_role("button", name="Light", exact=True).click()
    assert (
        page.locator("#log-container").evaluate("(el) => getComputedStyle(el).backgroundColor")
        == "rgb(250, 246, 239)"
    )
    page.locator("#tab-tools-catalog").click()
    page.locator("#toolGrid .tool-card").first.click()
    assert (
        page.locator(".tool-detail pre").first.evaluate("(el) => getComputedStyle(el).color")
        == "rgb(28, 23, 16)"
    )
    assert (
        page.locator(".wizard-step .step-num").first.evaluate(
            "(el) => getComputedStyle(el).colorScheme"
        )
        == "light"
    )
