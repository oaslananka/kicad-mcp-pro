"""Tests for the system tray module."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

# Ensure src is importable
SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

if TYPE_CHECKING:
    from collections.abc import Generator


# ---------------------------------------------------------------------------
# Import tests (without pystray)
# ---------------------------------------------------------------------------


class TestTrayImport:
    """Test tray module import behaviour."""

    def test_module_importable(self) -> None:
        """Test that the tray module can be imported."""

        # Clean module cache for fresh import
        if "kicad_mcp.tray" in sys.modules:
            del sys.modules["kicad_mcp.tray"]
        from kicad_mcp import tray

        assert tray is not None
        assert hasattr(tray, "_HAS_TRAY")
        assert hasattr(tray, "_HAS_PIL")

    def test_has_pil(self) -> None:
        """Verify PIL detection works (PIL is a dev dependency)."""
        from kicad_mcp import tray

        # PIL should be detected since it's a dev dependency
        # This test verifies the detection mechanism, not the value
        assert isinstance(tray._HAS_PIL, bool)

    def test_icon_creation_with_pil(self) -> None:
        """Test that _create_icon works when PIL is available."""
        from kicad_mcp.tray import _HAS_PIL, _create_icon

        if not _HAS_PIL:
            pytest.skip("PIL not available")

        icon = _create_icon()
        assert icon is not None
        assert icon.size == (64, 64)
        assert icon.mode == "RGBA"

    def test_icon_creation_without_pil(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that _create_icon raises ImportError when PIL is not available."""
        from kicad_mcp import tray

        monkeypatch.setattr(tray, "_HAS_PIL", False)
        with pytest.raises(ImportError, match="PIL"):
            tray._create_icon()


# ---------------------------------------------------------------------------
# KiCadTrayApp tests
# ---------------------------------------------------------------------------


class TestKiCadTrayApp:
    """Test the KiCadTrayApp class."""

    @pytest.fixture(autouse=True)
    def _ensure_pystray(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Ensure pystray is seen as available for tests that need it."""
        # Only run for tests that need it - the run() method checks _HAS_TRAY
        pass

    @pytest.fixture
    def mock_pystray(self) -> Generator[MagicMock]:
        """Mock the pystray module."""
        with patch.dict("sys.modules", {"pystray": MagicMock()}) as mock_modules:
            pystray_mock = mock_modules["pystray"]
            pystray_mock.MenuItem = MagicMock()
            pystray_mock.Menu = MagicMock()
            pystray_mock.Icon = MagicMock()
            pystray_mock.Menu.SEPARATOR = "---"
            yield pystray_mock

    @pytest.fixture
    def tray_app(self) -> Generator:
        """Create a KiCadTrayApp instance with mocked pystray availability."""
        from kicad_mcp.tray import KiCadTrayApp

        with patch("kicad_mcp.tray._HAS_TRAY", True):
            app = KiCadTrayApp()
            yield app

    def test_init(self, tray_app) -> None:
        """Test initial state of tray app."""
        assert tray_app._server_proc is None
        assert tray_app._server_port == 3334
        assert tray_app._running is False
        assert tray_app._icon is None

    def test_run_requires_pystray(self) -> None:
        """Test that run() exits when pystray is not available."""
        from kicad_mcp.tray import KiCadTrayApp

        app = KiCadTrayApp()
        with patch("kicad_mcp.tray._HAS_TRAY", False):
            with pytest.raises(SystemExit):
                app.run()

    def test_build_menu_structure(self, mock_pystray: MagicMock, tray_app) -> None:
        """Test that the menu has the expected items."""
        menu = tray_app._build_menu()
        assert menu is not None

    def test_stop_without_server(self, tray_app) -> None:
        """Test stop() when no server is running."""
        tray_app.stop()
        # Should not raise

    def test_stop_with_server(self, tray_app) -> None:
        """Test stop() when server is running."""
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None  # running
        tray_app._server_proc = mock_proc

        tray_app.stop()
        mock_proc.terminate.assert_called_once()

    def test_stop_kills_on_timeout(self, tray_app) -> None:
        """Test stop() kills the server if terminate times out."""

        mock_proc = MagicMock()
        mock_proc.poll.return_value = None  # running
        mock_proc.wait.side_effect = [subprocess.TimeoutExpired("cmd", 5), None]
        tray_app._server_proc = mock_proc

        tray_app.stop()
        mock_proc.terminate.assert_called_once()
        mock_proc.kill.assert_called_once()

    def test_start_server_creates_process(self, tray_app) -> None:
        """Test _action_start_server creates a subprocess."""
        mock_proc = MagicMock()
        mock_proc.poll.return_value = 0  # not running

        with patch("kicad_mcp.tray.subprocess.Popen", return_value=mock_proc) as mock_popen:
            with patch.object(tray_app, "_show_notification"):
                tray_app._action_start_server()
                mock_popen.assert_called_once()

    def test_start_server_skips_if_running(self, tray_app) -> None:
        """Test _action_start_server does nothing if server is already running."""
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None  # running
        tray_app._server_proc = mock_proc

        with patch("kicad_mcp.tray.subprocess.Popen") as mock_popen:
            tray_app._action_start_server()
            mock_popen.assert_not_called()

    def test_stop_server_action(self, tray_app) -> None:
        """Test _action_stop_server."""
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        tray_app._server_proc = mock_proc

        with patch.object(tray_app, "_show_notification"):
            tray_app._action_stop_server()
            mock_proc.terminate.assert_called_once()

    def test_action_run_drc_uses_canonical_runner(
        self,
        tray_app,
        tmp_path: Path,
    ) -> None:
        from kicad_mcp.validation.drc_runner import DrcRunResult

        pcb_file = tmp_path / "board.kicad_pcb"
        pcb_file.write_text("(kicad_pcb)", encoding="utf-8")
        output_dir = tmp_path / "output"
        cfg = MagicMock()
        cfg.pcb_file = pcb_file
        cfg.kicad_cli = Path("kicad-cli")
        cfg.ensure_output_dir.return_value = output_dir
        result = DrcRunResult(
            output_dir / "tray_drc_report.json",
            "findings",
            {"violations": [{"type": "clearance"}], "unconnected_items": []},
            5,
            "violations found",
            None,
        )

        with patch("kicad_mcp.config.get_config", return_value=cfg):
            with patch("kicad_mcp.discovery.get_cli_capabilities", return_value=MagicMock()):
                with patch(
                    "kicad_mcp.validation.drc_runner.run_drc_report",
                    return_value=result,
                ) as run_drc:
                    with patch("kicad_mcp.tray.subprocess.run") as direct_run:
                        with patch.object(tray_app, "_show_notification") as notify:
                            tray_app._action_run_drc()

        run_drc.assert_called_once()
        direct_run.assert_not_called()
        notify.assert_called_once_with("DRC completed with design findings")

    def test_action_show_status(self, tray_app) -> None:
        """Test _action_show_status calls build_health_report."""
        # Patch at the import source (diagnostics module) since tray
        # does `from .diagnostics import build_health_report` inside the method
        with patch("kicad_mcp.diagnostics.build_health_report") as mock_health:
            report = MagicMock(spec=["status", "checks"])
            report.status = "ok"
            report.checks = []
            mock_health.return_value = report
            with patch.object(tray_app, "_show_notification") as mock_notify:
                tray_app._action_show_status()
                mock_notify.assert_called_once()

    def test_action_quit_stops(self, tray_app) -> None:
        """Test _action_quit calls stop()."""
        with patch.object(tray_app, "stop") as mock_stop:
            tray_app._action_quit()
            mock_stop.assert_called_once()

    def test_show_notification(self, tray_app) -> None:
        """Test _show_notification calls icon.notify."""
        mock_icon = MagicMock()
        tray_app._icon = mock_icon

        tray_app._show_notification("Test message")
        mock_icon.notify.assert_called_once_with("Test message", title="KiCad MCP Pro")

    def test_show_notification_without_icon(self, tray_app) -> None:
        """Test _show_notification does not fail without icon."""
        tray_app._icon = None
        tray_app._show_notification("Test")
        # Should not raise

    def test_open_dashboard_starts_server_if_needed(self, tray_app) -> None:
        """Test _action_open_dashboard starts the server if not running."""
        tray_app._server_proc = None

        with patch("webbrowser.open") as mock_webbrowser:
            with patch.object(tray_app, "_action_start_server") as mock_start:
                tray_app._action_open_dashboard()
                mock_start.assert_called_once()
                mock_webbrowser.assert_called_once_with("http://127.0.0.1:3334/ui")

    def test_open_dashboard_skips_if_running(self, tray_app) -> None:
        """Test _action_open_dashboard does not start server if already running."""
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None  # running
        tray_app._server_proc = mock_proc

        with patch("webbrowser.open") as mock_webbrowser:
            with patch.object(tray_app, "_action_start_server") as mock_start:
                tray_app._action_open_dashboard()
                mock_start.assert_not_called()
                mock_webbrowser.assert_called_once()


# ---------------------------------------------------------------------------
# tray_main tests
# ---------------------------------------------------------------------------


class TestTrayMain:
    """Test the tray_main entry point."""

    def test_tray_main_without_pystray(self) -> None:
        """Test tray_main exits when pystray is not available."""
        with patch("kicad_mcp.tray._HAS_TRAY", False):
            with pytest.raises(SystemExit):
                from kicad_mcp.tray import tray_main

                tray_main()

    def test_tray_main_with_pystray(self) -> None:
        """Test tray_main creates KiCadTrayApp and runs."""
        mock_app = MagicMock()

        with patch("kicad_mcp.tray._HAS_TRAY", True):
            with patch("kicad_mcp.tray.KiCadTrayApp", return_value=mock_app):
                from kicad_mcp.tray import tray_main

                tray_main()
                mock_app.run.assert_called_once()

    def test_tray_main_passes_port(self) -> None:
        """Test tray_main passes a custom port to KiCadTrayApp."""
        mock_app = MagicMock()

        with patch("kicad_mcp.tray._HAS_TRAY", True):
            with patch("kicad_mcp.tray.KiCadTrayApp", return_value=mock_app) as mock_cls:
                from kicad_mcp.tray import tray_main

                tray_main(port=8080)
                mock_cls.assert_called_once_with(port=8080)
                mock_app.run.assert_called_once()

    def test_tray_main_keyboard_interrupt(self) -> None:
        """Test tray_main handles KeyboardInterrupt gracefully."""
        mock_app = MagicMock()
        mock_app.run.side_effect = KeyboardInterrupt()

        with patch("kicad_mcp.tray._HAS_TRAY", True):
            with patch("kicad_mcp.tray.KiCadTrayApp", return_value=mock_app):
                from kicad_mcp.tray import tray_main

                tray_main()
                mock_app.stop.assert_called_once()

    def test_tray_main_propagates_runtime_error(self) -> None:
        """Test tray_main propagates RuntimeError (caught by CLI handler)."""
        mock_app = MagicMock()
        mock_app.run.side_effect = RuntimeError("tray failure")

        with patch("kicad_mcp.tray._HAS_TRAY", True):
            with patch("kicad_mcp.tray.KiCadTrayApp", return_value=mock_app):
                from kicad_mcp.tray import tray_main

                with pytest.raises(RuntimeError, match="tray failure"):
                    tray_main()


# ---------------------------------------------------------------------------
# Icon creation tests
# ---------------------------------------------------------------------------


class TestIconCreation:
    """Test the _create_icon function."""

    def test_icon_requires_pil(self) -> None:
        """Test _create_icon raises ImportError when PIL is not available."""
        from kicad_mcp.tray import _create_icon

        with patch("kicad_mcp.tray._HAS_PIL", False):
            with pytest.raises(ImportError):
                _create_icon()

    def test_icon_size(self) -> None:
        """Test the icon is 64x64 when PIL is available."""
        from kicad_mcp.tray import _HAS_PIL, _create_icon

        if not _HAS_PIL:
            pytest.skip("PIL not available")

        icon = _create_icon()
        assert icon.size == (64, 64)

    def test_icon_mode(self) -> None:
        """Test the icon uses RGBA mode."""
        from kicad_mcp.tray import _HAS_PIL, _create_icon

        if not _HAS_PIL:
            pytest.skip("PIL not available")

        icon = _create_icon()
        assert icon.mode == "RGBA"


def test_import_tray_without_pillow_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The optional Pillow import must leave icon generation safely disabled."""
    import builtins
    import runpy

    original_import = builtins.__import__

    def reject_pillow(name, module_globals=None, module_locals=None, fromlist=(), level=0):
        if name == "PIL" or name.startswith("PIL."):
            raise ImportError("Pillow intentionally unavailable")
        return original_import(name, module_globals, module_locals, fromlist, level)

    with monkeypatch.context() as patcher:
        patcher.setattr(builtins, "__import__", reject_pillow)
        namespace = runpy.run_module("kicad_mcp.tray", run_name="kicad_mcp._optional_pillow_test")

    assert namespace["_HAS_PIL"] is False
    assert namespace["_HAS_TRAY"] is False
    assert namespace["Image"] is None
    assert namespace["ImageDraw"] is None
    with pytest.raises(ImportError, match="Pillow"):
        namespace["_create_icon"]()


@pytest.mark.parametrize("returncode,expected", [(1, "failed"), (0, "No files")])
def test_tray_gerber_does_not_claim_success_without_artifacts(
    tmp_path: Path, returncode: int, expected: str
) -> None:
    from kicad_mcp.tray import KiCadTrayApp

    board = tmp_path / "board.kicad_pcb"
    board.write_text("(kicad_pcb)", encoding="utf8")
    cfg = MagicMock()
    cfg.pcb_file = board
    cfg.operating_mode = "manufacturing"
    cfg.enable_experimental_tools = False
    cfg.kicad_cli = Path("kicad-cli")
    cfg.ensure_output_dir.return_value = tmp_path
    app = KiCadTrayApp()
    with (
        patch("kicad_mcp.config.get_config", return_value=cfg),
        patch("kicad_mcp.tools.export.get_config", return_value=cfg),
        patch("kicad_mcp.tools.export_support.get_config", return_value=cfg),
        patch("kicad_mcp.tools.export._active_variant_args", return_value=[]),
        patch(
            "kicad_mcp.tools.export.get_cli_capabilities",
            return_value=MagicMock(gerber_command="gerbers"),
        ),
        patch(
            "kicad_mcp.tools.export._run_cli_variants",
            return_value=(returncode, "", "export error"),
        ) as runner,
        patch(
            "kicad_mcp.tray.subprocess.run", return_value=MagicMock(returncode=returncode)
        ) as direct_run,
        patch.object(app, "_show_notification") as notify,
    ):
        app._action_export_gerber()
    direct_run.assert_not_called()
    assert runner.call_args.args[0][0][2] == "gerbers"
    assert expected.lower() in notify.call_args.args[0].lower()


@pytest.mark.parametrize("mode", ["readonly", "manufacturing"])
def test_tray_gerber_preserves_mode_gate_and_debug_notice(tmp_path: Path, mode: str) -> None:
    from kicad_mcp.tray import KiCadTrayApp

    cfg = MagicMock()
    cfg.pcb_file = tmp_path / "board.kicad_pcb"
    cfg.pcb_file.write_text("(kicad_pcb)", encoding="utf8")
    cfg.operating_mode = mode
    cfg.enable_experimental_tools = False
    service = MagicMock()
    service.export.return_value = "Gerber export completed in output:\n- board-F_Cu.gbr"
    app = KiCadTrayApp()
    with (
        patch("kicad_mcp.config.get_config", return_value=cfg),
        patch("kicad_mcp.tools.export.build_gerber_service", return_value=service) as build,
        patch.object(app, "_show_notification") as notify,
    ):
        app._action_export_gerber()
    if mode == "readonly":
        build.assert_not_called()
        assert "requires manufacturing" in notify.call_args.args[0]
    else:
        service.export.assert_called_once_with()
        assert notify.call_args.args[0].startswith("Debug export only:")


def test_tray_background_runner_and_watcher_handle_lifecycle() -> None:
    import threading

    from kicad_mcp.tray import KiCadTrayApp

    app = KiCadTrayApp()
    done = threading.Event()
    app._run_in_background(done.set)
    assert done.wait(timeout=2.0)

    # Clean exit -> stopped icon, no crash notification
    clean_proc = MagicMock()
    clean_proc.wait.return_value = 0
    app._running = True
    app._server_proc = clean_proc
    with (
        patch.object(app, "_update_icon") as update_icon,
        patch.object(app, "_show_notification") as notify,
    ):
        app._watch_server_process(clean_proc)
    assert app._server_proc is None
    update_icon.assert_called_once_with("stopped")
    notify.assert_not_called()

    # Non-zero exit -> error icon + notification
    crash_proc = MagicMock()
    crash_proc.wait.return_value = 2
    app._server_proc = crash_proc
    with (
        patch.object(app, "_update_icon") as update_icon,
        patch.object(app, "_show_notification") as notify,
    ):
        app._watch_server_process(crash_proc)
    assert app._server_proc is None
    update_icon.assert_called_once_with("error")
    assert "code 2" in notify.call_args.args[0]

    # Exception in wait -> returns silently
    broken_proc = MagicMock()
    broken_proc.wait.side_effect = OSError("wait failed")
    app._watch_server_process(broken_proc)


def test_tray_start_spawns_watcher_and_stop_when_already_stopped() -> None:
    from kicad_mcp.tray import KiCadTrayApp

    app = KiCadTrayApp()
    app._running = True
    mock_proc = MagicMock()
    mock_proc.poll.return_value = None
    mock_proc.pid = 4321
    mock_thread = MagicMock()

    with (
        patch("kicad_mcp.tray.subprocess.Popen", return_value=mock_proc),
        patch("kicad_mcp.tray.threading.Thread", return_value=mock_thread) as thread_cls,
        patch.object(app, "_show_notification"),
    ):
        app._action_start_server()

    thread_cls.assert_called_once_with(
        target=app._watch_server_process, args=(mock_proc,), daemon=True
    )
    mock_thread.start.assert_called_once_with()

    app._server_proc = None
    with patch.object(app, "_show_notification") as notify:
        app._action_stop_server()
    notify.assert_called_once_with("Server is already stopped")


def test_tray_open_dashboard_route_starts_server_and_logs_error() -> None:
    from kicad_mcp.tray import KiCadTrayApp

    app = KiCadTrayApp()
    app._server_proc = None

    with (
        patch.object(app, "_action_start_server") as start_srv,
        patch("kicad_mcp.tray.time.sleep") as sleep_fn,
        patch("webbrowser.open") as wb_open,
    ):
        app._open_dashboard_route("settings")

    start_srv.assert_called_once_with()
    sleep_fn.assert_called_once_with(1)
    wb_open.assert_called_once_with("http://127.0.0.1:3334/ui#/settings")

    with (
        patch.object(app, "_is_server_running", return_value=True),
        patch("webbrowser.open", side_effect=RuntimeError("no browser")),
    ):
        app._open_dashboard_route("logs")
