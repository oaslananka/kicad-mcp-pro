"""Fail-closed static host catalog and Gemini extension contract validation.

This check never starts an agent host, installs dependencies or connects to
private credentials. Real-host smoke evidence must be reviewed separately.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tomllib
from pathlib import Path
from typing import Any, TypeGuard

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "integrations" / "common" / "agent-host-evidence.json"
EXTENSION = ROOT / "integrations" / "gemini-cli" / "kicad-mcp-pro"

# CI invokes this checker as a file, not a package. Resolve its own trusted
# checkout root before importing the pinned native-evidence validator.
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

# Each maintained host has a different native configuration container.
_HOST_CONFIGS = {
    "claude-code": ("integrations/claude-code/.mcp.json.example", "mcpServers"),
    "codex": (".codex/config.example.toml", "mcp_servers"),
    "gemini-cli": ("integrations/gemini-cli/kicad-mcp-pro/gemini-extension.json", "mcpServers"),
    "cursor": ("integrations/cursor/mcp.example.json", "mcpServers"),
    "vscode-copilot": ("integrations/vscode/mcp.example.json", "servers"),
    "opencode": ("integrations/opencode/opencode.example.json", "mcp"),
}
_STDIO_ARGS = (["kicad-mcp-pro"], ["kicad-mcp-pro", "--transport", "stdio"])


def _gemini_stdio_args(version: object) -> list[str]:
    """Return only the reviewed, package-version-bound extension argv."""
    if not isinstance(version, str) or not version:
        return []
    return [
        "--from",
        f"kicad-mcp-pro=={version}",
        "kicad-mcp-pro",
        "--transport",
        "stdio",
    ]


def _read_object(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Missing or symlinked manifest: {path}")
    if path.suffix == ".toml":
        parsed = tomllib.loads(path.read_text(encoding="utf-8"))
    else:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected a configuration object: {path}")
    return parsed


def _valid_host_path(relative: object) -> TypeGuard[str]:
    """Reject non-relative or parent-traversing host catalog paths."""
    return (
        isinstance(relative, str)
        and not relative.startswith("/")
        and ".." not in Path(relative).parts
    )


def _check_host_files(root: Path, item: dict[str, Any], name: str, problems: list[str]) -> None:
    for field in ("configuration", "guide"):
        relative = item.get(field)
        if not _valid_host_path(relative):
            problems.append(f"Invalid {field} path for {name}")
            continue
        target = root / relative
        if not target.is_file() or target.is_symlink():
            problems.append(f"Missing {field} file for {name}: {relative}")


def _check_host_configuration(
    root: Path, item: dict[str, Any], name: str, problems: list[str]
) -> None:
    relative = item.get("configuration")
    if not _valid_host_path(relative):
        return
    expected = _HOST_CONFIGS.get(name)
    if expected is None:
        problems.append(f"Unreviewed agent host: {name}")
        return
    expected_path, container = expected
    if relative != expected_path:
        problems.append(f"Unexpected reviewed configuration path for {name}")
        return

    target = root / relative
    if not target.is_file():
        return
    try:
        config = _read_object(target)
    except ValueError as exc:
        problems.append(f"Invalid configuration for {name}: {exc}")
        return

    servers = config.get(container)
    if name == "opencode" and isinstance(servers, dict):
        servers = servers.get("servers")
    if not isinstance(servers, dict) or not servers:
        problems.append(f"No MCP servers defined for {name}")
        return
    server = servers.get("kicad")
    if not isinstance(server, dict):
        problems.append(f"Missing kicad MCP server for {name}")
        return

    expected_version = (
        _read_object(root / "packages/mcp-npm/package.json").get("version")
        if name == "gemini-cli"
        else None
    )
    _check_local_server(name, server, problems, expected_version)
    if name == "opencode":
        _check_opencode_v2_permissions(config, problems)


def _check_opencode_v2_permissions(config: dict[str, Any], problems: list[str]) -> None:
    """Prevent silently publishing legacy 1.x permission keys in a V2 example."""
    if "permission" in config or "agent" in config:
        problems.append("OpenCode V2 uses permissions/agents, not permission/agent")
        return

    def rule(action: str, effect: str) -> dict[str, str]:
        return {"action": action, "resource": "*", "effect": effect}

    required_global = [rule("kicad_*", "deny"), rule("edit", "ask"), rule("shell", "ask")]
    required_agent = [rule("kicad_*", "allow"), rule("edit", "deny"), rule("shell", "ask")]
    agents = config.get("agents")
    reviewer = agents.get("pcb-review") if isinstance(agents, dict) else None
    if isinstance(reviewer, dict) and "permission" in reviewer:
        problems.append("OpenCode V2 agent uses permissions, not permission")
        return
    if (
        config.get("permissions") != required_global
        or not isinstance(reviewer, dict)
        or reviewer.get("mode") != "primary"
        or reviewer.get("permissions") != required_agent
    ):
        problems.append("OpenCode V2 reviewed permission defaults have changed")


def _check_local_server(
    name: str, server: dict[str, Any], problems: list[str], version: object = None
) -> None:
    if name == "opencode":
        known_local_command = (
            server.get("type") == "local"
            and server.get("command")
            in (["uvx", "kicad-mcp-pro"], ["uvx", "kicad-mcp-pro", "--transport", "stdio"])
            and server.get("codemode") is False
            and "enabled" not in server
            and "args" not in server
        )
        env = server.get("environment")
    elif name == "gemini-cli":
        known_local_command = (
            server.get("type", "stdio") == "stdio"
            and server.get("command") == "uvx"
            and server.get("args") == _gemini_stdio_args(version)
        )
        env = server.get("env")
    else:
        known_local_command = (
            server.get("type", "stdio") == "stdio"
            and server.get("command") == "uvx"
            and server.get("args") in _STDIO_ARGS
        )
        env = server.get("env")

    if not known_local_command or any(key in server for key in ("url", "httpUrl", "trust")):
        problems.append(f"Unsafe or unexpected kicad MCP launch for {name}")
    expected_env = {
        "KICAD_MCP_PROFILE": "default",
        "KICAD_MCP_OPERATING_MODE": "readonly",
    }
    project_dirs = {
        "claude-code": "${CLAUDE_PROJECT_DIR:-.}",
        "cursor": ".",
        "vscode-copilot": "${workspaceFolder}",
        "opencode": ".",
    }
    if name in project_dirs:
        expected_env["KICAD_MCP_PROJECT_DIR"] = project_dirs[name]
    if env != expected_env:
        problems.append(
            f"Unsafe kicad MCP environment for {name}: expected reviewed readonly/default"
        )


# Only explicitly reviewed, fixed archives can appear in the catalog.
# Their native host execution is an observation, not independent attestation.
_CODEX_OBSERVATION = {
    "host": "codex",
    "hostVersion": "0.163.0",
    "os": "linux",
    "transport": "stdio",
    "sourceRevision": "9aa519b1bb82b3907eefedbba26285cf4431d856",
    "serverVersion": "4.5.0",
    "report": "2026-10-31-linux-codex-native-smoke.json",
    "verification": "structurally-complete-not-independently-attested",
}


# Installed-runtime observations retain their original sanitized bytes, rather
# than claiming that the module was loaded directly from the source checkout.
_INSTALLED_CODEX_OBSERVATIONS = [
    {
        "host": "codex",
        "hostVersion": "0.172.0",
        "os": "linux",
        "transport": "stdio",
        "sourceRevision": "a5c72e2368080aad1905d01d0917eb407823995d",
        "serverVersion": "4.26.0",
        "report": "2026-12-01-linux-codex-installed-readonly.json",
        "verification": "installed-readonly-not-independently-attested",
        "sha256": "b2cb604e43342198f9dd8f3baa6ae853c52322118dc7a7c2dbfb87afae5dfb3a",
    },
    {
        "host": "codex",
        "hostVersion": "0.169.0",
        "os": "windows",
        "transport": "stdio",
        "sourceRevision": "a5c72e2368080aad1905d01d0917eb407823995d",
        "serverVersion": "4.26.0",
        "report": "2026-12-01-windows-codex-installed-readonly.json",
        "verification": "installed-readonly-not-independently-attested",
        "sha256": "874c02472a114583069f627f6403f3b1ab1694b33c741f2251675357c990b037",
    },
    {
        "host": "codex",
        "hostVersion": "0.172.0",
        "os": "linux",
        "transport": "stdio",
        "sourceRevision": "47f45d45d6551132fa4466777bdc9e11a83509fd",
        "serverVersion": "4.30.1",
        "report": "2026-12-14-linux-codex-installed-readonly.json",
        "verification": "installed-readonly-not-independently-attested",
        "sha256": "c1cb06b906f91af5a07030714be7f10d104678c42244f5441b7a771526ff2ebc",
    },
]


# Bound separately observed real-client behavior to immutable, reviewed bytes.
# The original 15 Dec records remain immutable. A separately scoped 16 Dec
# OpenCode observation used a synthetic LOCAL model request to exercise a
# real native-host readonly tool RPC, not an independently accepted model turn.
_REVIEWED_2026_NATIVE_OBSERVATIONS = [
    {
        "host": "codex",
        "version": "0.172.0",
        "os": "linux",
        "transport": "stdio",
        "scope": "native-readonly-tool-call",
        "report": "2026-12-15-linux-codex-4310-verified.json",
        "sha256": "180ddfb3aa93c35b8c5d7b00530f9600dfedfa2877f09317b64f49e7f749e374",
    },
    {
        "host": "gemini-cli",
        "version": "0.73.0",
        "os": "linux",
        "transport": "stdio",
        "scope": "native-connected-skills-only",
        "report": "2026-12-15-linux-gemini-0730-connected.json",
        "sha256": "be45f973431b847bada7053011694a60f43bd1b22db0a1cc2cdebba5ee91a3e7",
    },
    {
        "host": "opencode",
        "version": "1.19.6",
        "os": "linux",
        "transport": "stdio",
        "scope": "native-connected-skills-only",
        "report": "2026-12-15-linux-opencode-1196-connected.json",
        "sha256": "90070e95e3c4c2e3251c3d223ba5c494062e1f343859d35a09f70597f0f2737a",
    },
    {
        "host": "opencode",
        "version": "2.4.3",
        "os": "linux",
        "transport": "stdio",
        "scope": "native-local-fixture-readonly-tool-call",
        "report": "2026-12-16-linux-opencode-243-readonly.json",
        "sha256": "b7a01e8b64605c71c0505e3f5c59f09418792ae2eadae7ecf09241d64e2c9589",
    },
]


def _load_2026_native_report(path: Path, expected_sha: str) -> object:
    """Accept only the exact reviewed ordinary report bytes; never follow a link."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16_384:
        raise ValueError("unreviewed-file")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise ValueError("changed-file")
    from scripts.check_agent_native_smoke_evidence import (
        _unique_json_object,  # noqa: PLC0415
    )

    return json.loads(raw, object_pairs_hook=_unique_json_object)


def _matches_2026_native_report(
    data: object, row: dict[str, str], shared: dict[str, object]
) -> bool:
    """Keep the observed host and narrow non-acceptance contract independent."""
    if not isinstance(data, dict) or any(data.get(k) != v for k, v in shared.items()):
        return False
    if (data.get("host"), data.get("version"), data.get("scope")) != (
        row["host"],
        row["version"],
        row["scope"],
    ):
        return False
    calls = 2 if row["host"] == "codex" else 0
    if data.get("hostToolCalls") != calls or data.get("verifiedReadOnlyToolCalls") is not (
        calls == 2
    ):
        return False
    if data.get("hostToolInventory") != (25 if calls else None):
        return False
    official = data.get("officialRelease")
    return (
        isinstance(official, dict)
        and isinstance(official.get("assetSha256"), str)
        and len(official["assetSha256"]) == 64
    )


def _matches_2026_opencode_fixture(data: object, row: dict[str, str], folder: Path) -> bool:
    """Bind the actual host RPC to a digest-pinned local-fixture observation.

    An offline deterministic model supplies the requested tool call; it is not
    independent host/binary attestation or a real-model compatibility pass.
    """
    if not isinstance(data, dict):
        return False
    expected = {
        "schemaVersion": "reviewed-agent-native-observation.v1",
        "host": "opencode",
        "version": "2.4.3",
        "observedOn": "2026-12-16",
        "os": "linux",
        "transport": "stdio",
        "scope": "native-local-fixture-readonly-tool-call",
        "sourceRevision": "a1dfd7a8224a82df111d395065f96de54073292c",
        "serverVersion": "4.32.1",
        "installedExecutableSha256": (
            "a96b460eb050b92ae49ab6598d6652790870c8e211c325ad907f89ebd54ea184"
        ),
        "hostToolInventory": 25,
        "hostToolCalls": 1,
        "verifiedReadOnlyToolCalls": True,
        "toolResultForwarded": True,
        "localDeterministicModelUsed": True,
        "externalModelUsed": False,
        "realCadFilesPresent": False,
        "writesAttempted": False,
        "independentFullSmokeAccepted": False,
        "independentBinaryAttestation": False,
        "sourceImportNotWheel": True,
    }
    if row["scope"] != expected["scope"] or any(data.get(k) != v for k, v in expected.items()):
        return False
    digest = data.get("sanitizedLogSha256")
    if not isinstance(digest, str) or len(digest) != 64:
        return False
    log = _load_2026_native_report(
        folder / "2026-12-16-linux-opencode-243-readonly-sanitized-log.json", digest
    )
    if not isinstance(log, dict):
        return False
    required = {
        "schemaVersion": "bounded-opencode-native-log.v1",
        "host": "opencode",
        "hostVersion": "2.4.3",
        "installedExecutableSha256": expected["installedExecutableSha256"],
        "sourceRevision": expected["sourceRevision"],
        "sourceVersion": "4.32.1",
        "sourceImportNotWheel": True,
        "transport": "stdio",
        "profile": "default",
        "operatingMode": "readonly",
        "isolatedNetwork": True,
        "isolatedMountAndPid": True,
        "mcpConnected": True,
        "deterministicLocalModel": True,
        "externalModelUsed": False,
        "hostReadOnlyToolCalled": "kicad_kicad_get_version",
        "hostToolStatus": "completed",
        "resultFormat": "markdown",
        "resultMcpProVersion": "4.32.1",
        "resultKiCadCliVersion": "10.0.9",
        "resultIpcConnection": "unavailable",
        "toolResultForwarded": True,
        "runExitCode": 0,
        "independentBinaryAttestation": False,
        "fullHostSmokeAccepted": False,
    }
    tools = log.get("hostToolInventory")
    return (
        all(log.get(k) == v for k, v in required.items())
        and isinstance(tools, list)
        and len(tools) == 25
        and tools == sorted(set(tools))
        and all(isinstance(name, str) and name.startswith("kicad_") for name in tools)
        and "kicad_kicad_get_version" in tools
        and log.get("sourceSkillsDiscovered")
        == [
            "drc-check",
            "fabrication-output",
            "kicad-design-review",
            "pcb-design",
            "schematic-review",
            "visual-excellence",
            "wired-subcircuit-design",
        ]
    )


def _check_2026_native_observations(
    root: Path, catalog: dict[str, Any], problems: list[str]
) -> None:
    if catalog.get("reviewed2026NativeObservations") != _REVIEWED_2026_NATIVE_OBSERVATIONS:
        problems.append("Invalid or unreviewed current native observation catalog")
        return
    folder = root / "docs/evidence/agent-host"
    shared = {
        "schemaVersion": "reviewed-agent-native-observation.v1",
        "observedOn": "2026-12-15",
        "os": "linux",
        "transport": "stdio",
        "serverVersion": "4.31.0",
        "releaseSource": "8a2c01dbe08e931bccb605eed5ad32114b40a204",
        "sourceSkillsDiscovered": 7,
        "discoveryConnected": True,
        "writesAttempted": False,
        "cadFilesUnchanged": 4,
        "ipcSocketBound": False,
        "modelTurnStarted": False,
        "independentFullSmokeAccepted": False,
    }
    for row in _REVIEWED_2026_NATIVE_OBSERVATIONS:
        try:
            data = _load_2026_native_report(folder / row["report"], row["sha256"])
            if row["host"] == "opencode" and row["version"] == "2.4.3":
                valid = _matches_2026_opencode_fixture(data, row, folder)
            else:
                valid = _matches_2026_native_report(data, row, shared)
            if not valid:
                raise ValueError("unsafe-report")
        except (OSError, ValueError, TypeError):
            problems.append("Missing, modified or unsafe current native observation")


def _check_reviewed_native_observation(
    root: Path, catalog: dict[str, Any], problems: list[str]
) -> None:
    """Bind reviewed native Codex observations to their exact archived bytes.

    Never promote a structural observation into a compatibility claim.
    Missing, modified, symlinked, or unreviewed evidence fails closed in CI.
    """
    if catalog.get("reviewedNativeObservations") != [
        _CODEX_OBSERVATION,
        *_INSTALLED_CODEX_OBSERVATIONS,
    ]:
        problems.append("Invalid or unreviewed native observation catalog")
        return

    from scripts.check_agent_native_smoke_evidence import (  # noqa: PLC0415
        _read_bounded_regular_file,
        _unique_json_object,
        validate_report,
        validate_sanitized_log,
    )

    folder = root / "docs/evidence/agent-host"
    for observation in _INSTALLED_CODEX_OBSERVATIONS:
        try:
            raw = _read_bounded_regular_file(folder / observation["report"], 32_768)
            if hashlib.sha256(raw).hexdigest() != observation["sha256"]:
                problems.append("Changed reviewed native observation bytes")
        except (OSError, ValueError):
            problems.append("Missing or invalid reviewed native observation bytes")
    try:
        report_bytes = _read_bounded_regular_file(folder / _CODEX_OBSERVATION["report"], 16_384)
        log_bytes = _read_bounded_regular_file(
            folder / "2026-10-31-linux-codex-native-sanitized-log.json", 32_768
        )
        report = json.loads(report_bytes, object_pairs_hook=_unique_json_object)
    except (OSError, ValueError, RecursionError):
        problems.append("Invalid or missing reviewed native observation evidence")
        return

    if not isinstance(report, dict):
        problems.append("Invalid reviewed native observation report")
        return

    fields = {
        "host": "host_id",
        "hostVersion": "host_version",
        "os": "os",
        "transport": "transport",
        "sourceRevision": "source_revision",
        "serverVersion": "server_version",
    }
    if any(report.get(field) != _CODEX_OBSERVATION[key] for key, field in fields.items()):
        problems.append("Mismatched reviewed native observation identity")
        return
    if validate_report(report, known_hosts=set(_HOST_CONFIGS)):
        problems.append("Invalid reviewed native observation report")
        return
    if validate_sanitized_log(report, log_bytes):
        problems.append("Invalid reviewed native observation log or digest")


def _check_host_row(root: Path, item: object, ids: set[str], problems: list[str]) -> None:
    if not isinstance(item, dict):
        problems.append("Host row is not an object")
        return
    name = item.get("id")
    if not isinstance(name, str) or not name or name in ids:
        problems.append(f"Duplicate or malformed host id: {name}")
        return
    ids.add(name)
    if item.get("smokeStatus") != "not-run":
        problems.append(
            f"Host smoke cannot be claimed without separately reviewed evidence: {name}"
        )
    _check_host_files(root, item, name, problems)
    _check_host_configuration(root, item, name, problems)


def _check_extension(root: Path, problems: list[str]) -> None:
    extension = _read_object(root / EXTENSION.relative_to(ROOT) / "gemini-extension.json")
    expected_version = _read_object(root / "packages/mcp-npm/package.json").get("version")
    if extension.get("name") != "kicad-mcp-pro":
        problems.append("Gemini extension name does not match installed directory")
    servers = extension.get("mcpServers")
    server = servers.get("kicad", {}) if isinstance(servers, dict) else {}
    if (
        not isinstance(server, dict)
        or server.get("command") != "uvx"
        or server.get("args") != _gemini_stdio_args(expected_version)
    ):
        problems.append("Gemini extension must launch the known local stdio server")
    env = server.get("env", {}) if isinstance(server, dict) else {}
    if (
        not isinstance(env, dict)
        or env.get("KICAD_MCP_OPERATING_MODE") != "readonly"
        or env.get("KICAD_MCP_PROFILE") != "default"
    ):
        problems.append("Gemini extension must fail closed in readonly/default mode")
    for unsafe in ("trust", "url", "httpUrl", "settings"):
        if unsafe in server:
            problems.append(f"Unreviewed Gemini server capability: {unsafe}")
    if extension.get("version") != expected_version:
        problems.append("Gemini extension and current package version have drifted")


def _check_vscode_workspace_example(root: Path, problems: list[str]) -> None:
    """Keep the public workspace example aligned with the reviewed host entry."""
    try:
        workspace = _read_object(root / ".vscode/mcp.example.json")
        integration = _read_object(root / "integrations/vscode/mcp.example.json")
    except (OSError, ValueError):
        problems.append("Missing or invalid VS Code workspace example")
        return
    if workspace != integration:
        problems.append("VS Code workspace example differs from reviewed integration")


def check(root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    catalog = _read_object(root / EVIDENCE.relative_to(ROOT))
    if catalog.get("schemaVersion") != 1 or catalog.get("evidenceScope") != "repository-static":
        problems.append("Invalid evidence schema or static-only scope")
    hosts = catalog.get("hosts")
    if not isinstance(hosts, list) or len(hosts) < 6:
        return ["Agent host catalog needs the six maintained local host entries"]
    ids: set[str] = set()
    for item in hosts:
        _check_host_row(root, item, ids, problems)
    if ids != set(_HOST_CONFIGS):
        problems.append("Missing or unreviewed agent host in catalog")
    _check_reviewed_native_observation(root, catalog, problems)
    _check_2026_native_observations(root, catalog, problems)
    _check_extension(root, problems)
    _check_vscode_workspace_example(root, problems)
    return problems


def main() -> int:
    problems = check()
    for item in problems:
        print(f"Agent host configuration: {item}")
    if not problems:
        print("Six local host configurations valid (static only); runtime smokes: not run")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
