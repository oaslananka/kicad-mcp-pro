"""Configuration for KiCad MCP Pro."""

from __future__ import annotations

import os
import threading
import warnings
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

from .path_safety import assert_within, normalize_workspace_root, relative_subpath, resolve_under

CONFIG_FILE = Path.home() / ".config" / "kicad-mcp-pro" / "config.toml"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
# Bind-all values are validation sentinels here; this module does not bind sockets.
BIND_ALL_HOSTS = {"0.0.0.0", "::"}  # noqa: S104


def _discover_kicad_cli() -> Path:
    from .discovery import discover_kicad_cli

    return discover_kicad_cli()


def _discover_library_paths(cli_path: Path) -> dict[str, Path | None]:
    from .discovery import discover_library_paths

    return discover_library_paths(cli_path)


def _scan_project_dir(project_dir: Path) -> dict[str, Path | None]:
    from .discovery import scan_project_dir

    return scan_project_dir(project_dir)


class KiCadMCPConfig(BaseSettings):
    """All server configuration in one place."""

    model_config = SettingsConfigDict(
        env_prefix="KICAD_MCP_",
        # A cloned KiCad project is untrusted input, never a settings source.
        # Explicit _env_file=... remains available to trusted Python callers.
        env_file=None,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    kicad_cli: Path = Field(
        default_factory=_discover_kicad_cli,
        description="Path to the kicad-cli executable.",
    )
    freerouting_jar: Path | None = Field(default=None)
    freerouting_cli: Path | None = Field(default=None)
    freerouting_image: str = Field(default="ghcr.io/freerouting/freerouting:2.1.0")
    docker_executable: str = Field(default="docker")
    java_executable: str = Field(default="java")
    freerouting_timeout_sec: float = Field(default=900.0, gt=1.0, le=7200.0)
    ngspice_cli: Path | None = Field(default=None)
    boardreadyops_cli: Path | None = Field(
        default=None, description="Absolute path of an installed BoardReadyOps."
    )
    boardreadyops_timeout_sec: float = Field(default=300.0, ge=1.0, le=3600.0)
    physics_solver_manifest: Path | None = Field(
        default=None, description="Operator-owned absolute runtime manifest for reference physics."
    )
    ngspice_model_roots: tuple[Path, ...] = Field(default=())
    ngspice_isolation: Literal["trusted-local", "linux-isolated"] = Field(default="trusted-local")
    kicad_socket_path: str | Path | None = Field(default=None)
    kicad_token: str | None = Field(default=None)
    workspace_root: Path | None = Field(default=None)

    project_dir: Path | None = Field(default=None)
    project_file: Path | None = Field(default=None)
    pcb_file: Path | None = Field(default=None)
    sch_file: Path | None = Field(default=None)
    output_dir: Path | None = Field(default=None)
    read_output_dir: Path | None = Field(
        default=None,
        description=(
            "Private folder for files that a read-only call creates while it runs. "
            "When set, no output is written into the project."
        ),
    )
    project_board_only: bool = Field(
        default=False,
        description=(
            "Use the board open in KiCad only when it is the selected project's own board. "
            "Set for every worker that is limited to one project."
        ),
    )

    symbol_library_dir: Path | None = Field(default=None)
    footprint_library_dir: Path | None = Field(default=None)

    transport: Literal["stdio", "http", "sse", "streamable-http"] = Field(default="stdio")
    protocol_lane: Literal["stable", "2026-07-28-rc"] = Field(
        default="stable",
        description="MCP protocol lane. The 2026 canary selector uses the native SDK v2 path.",
    )
    host: str = Field(default="127.0.0.1")
    port: int = Field(default=3334)
    mount_path: str = Field(default="/mcp")
    cors_origins: str = Field(default="")
    auth_token: str | None = Field(default=None)
    http_boundary: Literal["direct", "loopback-proxy", "tls-proxy"] = Field(
        default="direct",
        description=(
            "HTTP exposure boundary: direct socket, bind-all container published to loopback, "
            "or trusted TLS-terminating proxy/tunnel."
        ),
    )
    public_base_url: str | None = Field(
        default=None,
        description=(
            "Externally reachable HTTP origin for a protected deployment boundary. "
            "Use HTTPS for remote access or loopback HTTP for container-to-host "
            "loopback publishing."
        ),
    )
    tls_cert_file: Path | None = Field(default=None)
    tls_key_file: Path | None = Field(default=None)
    allow_query_token_auth: bool = Field(default=False)
    legacy_sse: bool = Field(default=False)
    stateful_http: bool = Field(default=False)
    enable_metrics: bool = Field(default=False)
    telemetry_enabled: bool = Field(default=False)
    otel_endpoint: str | None = Field(default=None)
    otel_headers: str = Field(default="")
    otel_service_name: str = Field(default="kicad-mcp-pro")
    otel_protocol: Literal["http/protobuf", "grpc"] = Field(default="http/protobuf")
    telemetry_buffer_max_events: int = Field(default=100, ge=0, le=1000)
    studio_watch_dir: Path | None = Field(default=None)
    profile: Literal[
        "default",
        "review",
        "build",
        "release",
        "expert",
        "full",
        "minimal",
        "beginner",
        "read_only_inspection",
        "schematic_only",
        "schematic_authoring",
        "pcb_only",
        "pcb_layout",
        "manufacturing",
        "manufacturing_release",
        "builder",
        "critic",
        "release_manager",
        "high_speed",
        "power",
        "simulation",
        "analysis",
        "pcb",
        "schematic",
        "agent_full",
    ] = Field(default="default")
    operating_mode: Literal["readonly", "write", "manufacturing", "experimental"] = Field(
        default="readonly",
        description="Risk-oriented tool exposure mode.",
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(default="INFO")
    log_format: Literal["json", "text", "console"] = Field(default="console")
    log_file: Path | None = Field(default=None)
    log_max_bytes: int = Field(default=5_000_000, ge=1024, le=1_000_000_000)
    log_backup_count: int = Field(default=3, ge=1, le=20)
    log_schematic_item_details: bool = Field(
        default=False,
        description="Opt-in per-item schematic dependency trace at DEBUG level.",
    )

    enable_experimental_tools: bool = Field(default=False)
    enable_persistent_pcb_state: bool = Field(
        default=False, description="Opt-in local saved PCB graph updates on explicit pcb_save."
    )
    enable_tasks: bool = Field(
        default=False,
        description=(
            "Opt-in to the experimental MCP Tasks extension for draft/future MCP protocol work."
        ),
    )
    filter_runtime_tools: bool = Field(
        default=True,
        description="Filter out tools requiring live KiCad IPC if the connection is down.",
    )
    ipc_connection_timeout: float = Field(default=10.0, gt=0.1, le=120.0)
    ipc_retries: int = Field(default=2, ge=0, le=10)
    ipc_cache_ttl: float = Field(default=5.0, gt=0.5, le=60.0)
    headless: bool = Field(default=False)
    cli_timeout: float = Field(default=120.0, gt=0.1, le=600.0)
    max_items_per_response: int = Field(default=200, ge=1, le=2000)
    max_text_response_chars: int = Field(default=50000, ge=1000, le=500000)
    _project_dir_explicit: bool = False

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # No ambient project .env is loaded. Pydantic's dotenv source is inert
        # by default, but still supports a trusted caller's explicit _env_file.
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            TomlConfigSettingsSource(settings_cls, toml_file=CONFIG_FILE),
            file_secret_settings,
        )

    @model_validator(mode="before")
    @classmethod
    def _apply_env_aliases(cls, values: object) -> object:
        """Apply interoperability aliases that do not fit the KICAD_MCP_ prefix."""
        if not isinstance(values, dict):
            return values

        aliases = {
            "kicad_token": ("KICAD_API_TOKEN", "KICAD_MCP_KICAD_TOKEN"),
            "kicad_socket_path": ("KICAD_API_SOCKET", "KICAD_MCP_KICAD_SOCKET_PATH"),
            "kicad_cli": ("KICAD_CLI_PATH", "KICAD_MCP_KICAD_CLI"),
            "workspace_root": ("KICAD_MCP_WORKSPACE_ROOT",),
            "ipc_retries": ("KICAD_MCP_RETRIES",),
            "headless": ("KICAD_MCP_HEADLESS",),
            "otel_endpoint": ("OTEL_EXPORTER_OTLP_ENDPOINT",),
            "otel_headers": ("OTEL_EXPORTER_OTLP_HEADERS",),
            "otel_service_name": ("OTEL_SERVICE_NAME",),
            "otel_protocol": ("OTEL_EXPORTER_OTLP_PROTOCOL",),
        }
        updated = dict(values)
        for field_name, env_names in aliases.items():
            if field_name in updated and updated[field_name] not in (None, ""):
                continue
            for env_name in env_names:
                raw = os.environ.get(env_name)
                if raw not in (None, ""):
                    updated[field_name] = raw
                    break

        if "ipc_connection_timeout" not in updated or updated["ipc_connection_timeout"] in (
            None,
            "",
        ):
            timeout_ms = os.environ.get("KICAD_MCP_TIMEOUT_MS")
            if timeout_ms not in (None, ""):
                updated["ipc_connection_timeout"] = float(str(timeout_ms)) / 1000.0

        if updated.get("otel_endpoint") not in (None, ""):
            updated["telemetry_enabled"] = True

        return updated

    @field_validator(
        "kicad_cli",
        "freerouting_jar",
        "freerouting_cli",
        "ngspice_cli",
        "boardreadyops_cli",
        "project_dir",
        "project_file",
        "pcb_file",
        "sch_file",
        "output_dir",
        "read_output_dir",
        "workspace_root",
        "symbol_library_dir",
        "footprint_library_dir",
        "log_file",
        "tls_cert_file",
        "tls_key_file",
        mode="before",
    )
    @classmethod
    def _normalize_paths(cls, value: object) -> object:
        if value in (None, ""):
            return None
        if isinstance(value, Path):
            return value.expanduser()
        if isinstance(value, str):
            return Path(value).expanduser()
        return value

    @field_validator("kicad_socket_path", mode="before")
    @classmethod
    def _normalize_kicad_socket_path(cls, value: object) -> object:
        """Preserve NNG endpoint URIs while expanding plain filesystem paths."""
        if value in (None, ""):
            return None
        if isinstance(value, Path):
            return value.expanduser()
        if isinstance(value, str):
            endpoint = value.strip()
            if "://" in endpoint:
                return endpoint
            return Path(endpoint).expanduser()
        return value

    @field_validator("mount_path")
    @classmethod
    def _normalize_mount_path(cls, value: str) -> str:
        normalized = value.strip() or "/"
        if not normalized.startswith("/"):
            normalized = f"/{normalized}"
        if len(normalized) > 1:
            normalized = normalized.rstrip("/")
        return normalized

    @field_validator("cors_origins")
    @classmethod
    def _validate_cors_origins(cls, value: str) -> str:
        origins = [item.strip() for item in value.split(",") if item.strip()]
        for origin in origins:
            if origin == "*":
                raise ValueError(
                    "KICAD_MCP_CORS_ORIGINS cannot contain '*'. "
                    "Use an explicit local origin allowlist instead."
                )
            parsed = urlparse(origin)
            if parsed.scheme not in {"http", "https", "vscode-webview"} or not parsed.netloc:
                raise ValueError(
                    "KICAD_MCP_CORS_ORIGINS entries must be fully qualified "
                    "HTTP, HTTPS, or vscode-webview URLs."
                )
        return ",".join(origins)

    @field_validator("public_base_url")
    @classmethod
    def _validate_public_base_url(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        normalized = value.strip().rstrip("/")
        parsed = urlparse(normalized)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("public_base_url must be a fully qualified HTTP(S) origin")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("public_base_url cannot contain credentials, query, or fragment")
        try:
            parsed_port = parsed.port
        except ValueError as exc:
            raise ValueError("public_base_url must contain a valid port") from exc
        if parsed.netloc.endswith(":") and parsed_port is None:
            raise ValueError("public_base_url must contain a valid port")
        if parsed.path not in {"", "/"}:
            raise ValueError(
                "public_base_url must not contain a path; mount_path is appended separately"
            )
        if parsed.scheme == "http" and parsed.hostname.strip().casefold() not in LOOPBACK_HOSTS:
            raise ValueError("public_base_url must use HTTPS or loopback HTTP")
        return normalized

    @field_validator("transport", mode="before")
    @classmethod
    def _normalize_transport(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip().casefold()
            if normalized == "http":
                return "streamable-http"
            return normalized
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_log_level(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip().upper()
            return "WARNING" if normalized == "WARN" else normalized
        return value

    @field_validator("log_format", "profile", "otel_protocol", mode="before")
    @classmethod
    def _normalize_lowercase_literals(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip().casefold()
        return value

    @field_validator("operating_mode", mode="before")
    @classmethod
    def _normalize_operating_mode(cls, value: object) -> object:
        if value in (None, ""):
            return "readonly"
        if isinstance(value, str):
            normalized = value.strip().casefold().replace("_", "-")
            aliases = {"read-only": "readonly", "ro": "readonly", "mfg": "manufacturing"}
            return aliases.get(normalized, normalized)
        return value

    @field_validator("ngspice_model_roots")
    @classmethod
    def _validate_ngspice_model_roots(cls, roots: tuple[Path, ...]) -> tuple[Path, ...]:
        expanded = tuple(root.expanduser() for root in roots)
        if any(not root.is_absolute() for root in expanded):
            raise ValueError("ngspice model roots must be absolute owner-configured directories.")
        return expanded

    @field_validator("kicad_cli")
    @classmethod
    def _validate_kicad_cli(cls, value: Path) -> Path:
        if not value.exists():
            warnings.warn(
                (
                    f"kicad-cli was not found at {value}. Export tools will remain unavailable "
                    "until KICAD_MCP_KICAD_CLI points to a valid executable."
                ),
                stacklevel=2,
            )
        return value

    @model_validator(mode="after")
    def resolve_paths(self) -> KiCadMCPConfig:
        """Resolve project-relative defaults without trusting an ambient CLI."""
        # A relative operator-supplied executable would be resolved against
        # whichever (possibly attacker-controlled) project the MCP host opens.
        # The internal Windows "kicad-cli" discovery sentinel is not a user
        # override, and remains available only when the field is absent.
        if "kicad_cli" in self.model_fields_set and not self.kicad_cli.is_absolute():
            raise ValueError(
                "An explicitly configured kicad_cli must be an absolute executable path"
            )
        self._project_dir_explicit = self.project_dir is not None and (
            "project_dir" in self.model_fields_set
        )
        self._refresh_paths()
        if (
            "kicad_cli" in self.model_fields_set
            and self.project_dir is not None
            and self.kicad_cli.resolve().is_relative_to(self.project_dir.resolve())
        ):
            raise ValueError(
                "An explicitly configured kicad_cli must be outside the active project"
            )
        self._validate_http_transport_security()
        self._validate_protocol_lane()
        return self

    def _validate_protocol_lane(self) -> None:
        """Reject incompatible runtime modes for non-default protocol lanes."""
        if self.enable_tasks:
            raise ValueError(
                "Legacy MCP Tasks are unavailable on MCP Python SDK v2; "
                "the final io.modelcontextprotocol/tasks extension is not implemented."
            )
        if self.protocol_lane == "stable":
            return
        if self.transport != "streamable-http":
            raise ValueError("MCP protocol lane 2026-07-28-rc requires transport='streamable-http'")
        if self.stateful_http:
            raise ValueError("MCP protocol lane 2026-07-28-rc requires stateful_http=false")
        if self.legacy_sse:
            raise ValueError("MCP protocol lane 2026-07-28-rc does not support legacy_sse")

    def _validate_http_transport_security(self) -> None:
        """Fail closed before exposing HTTP transports on non-loopback interfaces."""
        if self.transport == "stdio":
            return

        self._validate_tls_configuration()
        normalized_host = self.host.strip().casefold()
        exposed_host = normalized_host not in LOOPBACK_HOSTS
        self._validate_protected_http_auth(exposed_host=exposed_host)

        if self.http_boundary == "loopback-proxy":
            self._validate_loopback_proxy_boundary(normalized_host=normalized_host)
            return
        if self.http_boundary == "tls-proxy":
            self._validate_tls_proxy_boundary()
            return
        self._validate_direct_http_boundary(
            normalized_host=normalized_host,
            exposed_host=exposed_host,
        )

    def _validate_tls_configuration(self) -> None:
        """Require complete, existing certificate material when direct TLS is configured."""
        has_cert = self.tls_cert_file is not None
        has_key = self.tls_key_file is not None
        if has_cert != has_key:
            raise ValueError("tls_cert_file and tls_key_file must be configured together")
        if not self.direct_tls_enabled:
            return
        if self.tls_cert_file is not None and not self.tls_cert_file.is_file():
            raise ValueError(f"tls_cert_file does not exist or is not a file: {self.tls_cert_file}")
        if self.tls_key_file is not None and not self.tls_key_file.is_file():
            raise ValueError(f"tls_key_file does not exist or is not a file: {self.tls_key_file}")

    def _validate_protected_http_auth(self, *, exposed_host: bool) -> None:
        """Require a strong token for every remotely protected HTTP boundary."""
        protected_transport = exposed_host or self.http_boundary == "tls-proxy"
        if not protected_transport:
            return
        if not self.auth_token:
            raise ValueError("protected HTTP transport requires auth_token")
        if len(self.auth_token) < 32:
            raise ValueError(
                "HTTP auth_token for protected transport must be at least 32 characters"
            )

    def _validate_loopback_proxy_boundary(self, *, normalized_host: str) -> None:
        """Validate bind-all container publishing that is exposed only on host loopback."""
        if normalized_host not in BIND_ALL_HOSTS:
            raise ValueError("loopback-proxy requires a bind-all host")
        if self.direct_tls_enabled:
            raise ValueError("loopback-proxy cannot also enable direct TLS")
        if self.public_base_url is None:
            raise ValueError("loopback-proxy requires public_base_url")
        parsed = urlparse(self.public_base_url)
        if parsed.scheme != "http" or parsed.hostname not in LOOPBACK_HOSTS:
            raise ValueError("loopback-proxy public_base_url must be loopback HTTP")

    def _validate_tls_proxy_boundary(self) -> None:
        """Validate a trusted external TLS-terminating proxy or tunnel boundary."""
        if self.direct_tls_enabled:
            raise ValueError("tls-proxy cannot also enable direct TLS")
        if self.public_base_url is None:
            raise ValueError("tls-proxy requires public_base_url")
        if urlparse(self.public_base_url).scheme != "https":
            raise ValueError("tls-proxy public_base_url must use HTTPS")

    def _validate_direct_http_boundary(
        self,
        *,
        normalized_host: str,
        exposed_host: bool,
    ) -> None:
        """Validate HTTP served directly by this process, including direct TLS."""
        if self.public_base_url is not None and not self.direct_tls_enabled:
            raise ValueError(
                "public_base_url requires an explicit http_boundary when TLS is not direct"
            )
        if exposed_host and not self.direct_tls_enabled:
            raise ValueError(
                "HTTP transport on non-loopback host requires direct TLS or a protected public "
                "endpoint via explicit http_boundary"
            )
        if exposed_host and normalized_host in BIND_ALL_HOSTS and self.public_base_url is None:
            raise ValueError(
                "bind-all direct TLS requires public_base_url for safe endpoint advertisement"
            )
        if self.public_base_url is not None and urlparse(self.public_base_url).scheme != "https":
            raise ValueError("direct TLS public_base_url must use HTTPS")

    @property
    def direct_tls_enabled(self) -> bool:
        """Return whether uvicorn should terminate TLS directly."""
        return self.tls_cert_file is not None and self.tls_key_file is not None

    @property
    def advertised_http_base_url(self) -> str:
        """Return the supported externally reachable HTTP origin for discovery/auth metadata."""
        if self.public_base_url is not None:
            return self.public_base_url
        host = self.host if self.host not in BIND_ALL_HOSTS else "127.0.0.1"
        if ":" in host and not (host.startswith("[") and host.endswith("]")):
            host = f"[{host}]"
        scheme = "https" if self.direct_tls_enabled else "http"
        return f"{scheme}://{host}:{self.port}"

    def _infer_project_dir(self) -> Path | None:
        for candidate in (self.project_file, self.pcb_file, self.sch_file):
            if candidate is not None:
                return candidate.parent
        return None

    def _apply_project_scan(self, project_dir: Path) -> None:
        scan = _scan_project_dir(project_dir)
        self.project_file = self.project_file or scan["project"]
        self.pcb_file = self.pcb_file or scan["pcb"]
        self.sch_file = self.sch_file or scan["schematic"]
        for field_name in ("project_file", "pcb_file", "sch_file"):
            path = getattr(self, field_name)
            if path is not None:
                setattr(self, field_name, path.expanduser().resolve())
        self.output_dir = self.output_dir or project_dir / "output"

    def _refresh_paths(self) -> None:
        """Refresh derived project and library paths."""
        if self.project_dir is None:
            self.project_dir = self._infer_project_dir()

        if self.project_dir is not None:
            self._apply_project_scan(self.project_dir)

        libraries = _discover_library_paths(self.kicad_cli)
        self.symbol_library_dir = self.symbol_library_dir or libraries.get("symbols")
        self.footprint_library_dir = self.footprint_library_dir or libraries.get("footprints")
        self._validate_workspace_membership()

    def _validate_workspace_membership(self) -> None:
        """Ensure active KiCad files remain in-project and all paths stay in-workspace."""
        if self.project_dir is not None:
            project_root = self.project_dir.expanduser().resolve()
            for path in (self.project_file, self.pcb_file, self.sch_file):
                if path is not None:
                    assert_within(project_root, path)

        if self.workspace_root is None:
            return
        root = self.workspace_root.resolve()
        for path in (
            self.project_dir,
            self.project_file,
            self.pcb_file,
            self.sch_file,
            self.output_dir,
        ):
            if path is not None:
                assert_within(root, path.resolve())

    @property
    def project_root(self) -> Path:
        """Return the root directory used for path-safe operations."""
        if self.project_dir is not None:
            return self.project_dir.resolve()
        return Path.cwd().resolve()

    @property
    def workspace(self) -> Path:
        """Return the root directory used for workspace-safe operations."""
        return normalize_workspace_root(self.workspace_root, fallback=self.project_root)

    @property
    def timeout_ms(self) -> int:
        """Return the IPC timeout in milliseconds for diagnostics."""
        return int(self.ipc_connection_timeout * 1000)

    def ensure_output_dir(self, subdir: str | None = None) -> Path:
        """Create and return the output directory."""
        private = self.read_output_dir
        if private is None:
            base = (self.output_dir or ((self.project_dir or self.workspace) / "output")).resolve()
            assert_within(self.workspace, base)
        else:
            base = private.resolve(strict=True)
        target = base
        if subdir:
            candidate = relative_subpath(subdir)
            target = (base / candidate).resolve()
            try:
                target.relative_to(base)
            except ValueError as exc:
                raise ValueError("The requested output directory escapes the output root.") from exc
            if private is None:
                assert_within(self.workspace, target)
        target.mkdir(parents=True, exist_ok=True)
        return target

    def resolve_within_project(self, raw_path: str | Path, *, allow_absolute: bool = True) -> Path:
        """Resolve a path relative to the project root and prevent traversal."""
        resolved = resolve_under(self.project_root, raw_path, allow_absolute=allow_absolute)
        self._assert_within_project(resolved)
        assert_within(self.workspace, resolved)
        return resolved

    def _assert_within_project(self, path: Path) -> None:
        try:
            path.relative_to(self.project_root)
        except ValueError as exc:
            raise ValueError("The requested path escapes the active project directory.") from exc

    def apply_project(
        self,
        project_dir: Path,
        *,
        project_file: Path | None = None,
        pcb_file: Path | None = None,
        sch_file: Path | None = None,
        output_dir: Path | None = None,
        explicit: bool = True,
    ) -> None:
        """Mutate the active project settings, or leave them untouched if rejected."""
        previous = (
            self.project_dir,
            self.project_file,
            self.pcb_file,
            self.sch_file,
            self.output_dir,
            self.symbol_library_dir,
            self.footprint_library_dir,
            self._project_dir_explicit,
        )
        try:
            self.project_dir = project_dir.resolve()
            self.project_file = project_file.resolve() if project_file else None
            self.pcb_file = pcb_file.resolve() if pcb_file else None
            self.sch_file = sch_file.resolve() if sch_file else None
            self.output_dir = output_dir.resolve() if output_dir else self.project_dir / "output"
            self._validate_workspace_membership()
            self._project_dir_explicit = explicit
            self._refresh_paths()
        except BaseException:
            (
                self.project_dir,
                self.project_file,
                self.pcb_file,
                self.sch_file,
                self.output_dir,
                self.symbol_library_dir,
                self.footprint_library_dir,
                self._project_dir_explicit,
            ) = previous
            raise

    @property
    def cors_origin_list(self) -> list[str]:
        """Return configured CORS origins as a normalized list."""
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def project_dir_is_explicit(self) -> bool:
        """Return True when the active project came from explicit user configuration."""
        return self._project_dir_explicit

    def safe_diagnostics(self) -> dict[str, object]:
        """Return sanitized config values for health and doctor output."""
        return {
            "workspace_root": str(self.workspace) if self.workspace else None,
            "project_dir": str(self.project_dir) if self.project_dir else None,
            "project_file": str(self.project_file) if self.project_file else None,
            "pcb_file": str(self.pcb_file) if self.pcb_file else None,
            "sch_file": str(self.sch_file) if self.sch_file else None,
            "output_dir": str(self.output_dir) if self.output_dir else None,
            "timeout_ms": self.timeout_ms,
            "retries": self.ipc_retries,
            "headless": self.headless,
            "log_level": self.log_level,
            "log_format": self.log_format,
            "telemetry_enabled": self.telemetry_enabled,
            "otel_endpoint": {"configured": self.otel_endpoint is not None},
            "otel_headers": {"configured": bool(self.otel_headers)},
            "otel_service_name": self.otel_service_name,
            "otel_protocol": self.otel_protocol,
            "telemetry_buffer_max_events": self.telemetry_buffer_max_events,
            "transport": self.transport,
            "protocol_lane": self.protocol_lane,
            "host": self.host,
            "port": self.port,
            "mount_path": self.mount_path,
            "stateful_http": self.stateful_http,
            "auth_token": {"configured": self.auth_token is not None},
            "kicad_token": {"configured": self.kicad_token is not None},
        }


_config_lock = threading.Lock()
_config: KiCadMCPConfig | None = None


def get_config() -> KiCadMCPConfig:
    """Return the lazy singleton config."""
    global _config
    with _config_lock:
        if _config is None:
            _config = KiCadMCPConfig()
    return _config


def reset_config() -> None:
    """Reset cached config for tests."""
    global _config
    with _config_lock:
        _config = None
