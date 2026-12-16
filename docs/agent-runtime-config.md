# Agent Runtime Configuration

This document gives copyable configuration examples for running KiCad MCP Pro from popular MCP-capable agent runtimes.

## Claude Code

The repository includes both:

- `.claude-plugin/plugin.json`, which declares the **seven skills** and references
  the bundled `.mcp.json` server configuration.
- `.mcp.json`, which launches the local server in `readonly/default` mode.
  Loading the plugin does not install `uvx`, Python, or KiCad. Verify both host
  discovery and the actual MCP connection after loading it.

Portable Agent Plugins hosts can use the generated root `plugin.json` and
`mcp.json` alongside the same canonical `skills/`. The launcher is version-pinned
to the package release. No marketplace publication is implied. For installed
Python packages, [quickstart](agents/install.md#fast-local-setup) merges MCP
configuration and installs the bundled skills without cloning this repository.

Validate the plugin locally:

```bash
claude plugin validate .
```

Run Claude Code with this plugin directory for one session:

```bash
claude --plugin-dir .
```

## Codex CLI

Use `.codex/config.example.toml` as a starting point. Copy the `[mcp_servers.kicad]` block into your Codex config file and adjust command arguments if needed.

## VS Code / GitHub Copilot

Use `.vscode/mcp.example.json` as the workspace MCP configuration example. It matches the reviewed integration example (local stdio, explicit readonly/default and project scope). Merge the `kicad` server entry into an existing configuration instead of replacing unrelated settings; preserve existing sandbox policy. If the host does not expand the workspace path, supply the absolute KiCad project directory or use guided setup. A configured server is not proof of native Copilot connection.

## OpenCode

For OpenCode **2.x**, use `integrations/opencode/opencode.example.json` as a project-level MCP example; it uses `mcp.servers.kicad`. Copy it to `opencode.json` or merge only its `mcp.servers.kicad` entry into existing settings. The CLI `kicad-mcp-pro setup opencode` defaults to 2.x without running the host CLI. For OpenCode **1.x**, set `KICAD_MCP_OPENCODE_CONFIG_VERSION=1` for that setup command or use `integrations/opencode/opencode.v1.example.json` (legacy `mcp.kicad`). Do not mix these server schemas when migrating a client.

OpenCode discovers project-local skills from `.opencode/skills/<name>/SKILL.md`.
These and the cross-client `.agents/skills/<name>/SKILL.md` copies are generated
from the single `skills/` source using `python scripts/sync_agent_skills.py --write`;
CI rejects drift using `--check`. Do not edit the mirrors directly.

Local MCP server command:

```bash
uvx kicad-mcp-pro --transport stdio
```

Typical prompt hint:

```text
Use the kicad-mcp-pro MCP tools and the pcb-design skill to review this KiCad board.
```

## Cursor and other MCP clients

Most MCP-compatible clients can use the same stdio launch command:

```bash
uvx kicad-mcp-pro --transport stdio
```

## Validation checklist

1. Confirm the command starts: `uvx kicad-mcp-pro --help`.
2. Validate plugin metadata: `claude plugin validate .`.
3. Start an MCP-capable client with the configured server.
4. Call a safe read-only diagnostic tool such as `kicad_get_server_info` or `kicad_get_project_info`.
5. Use the KiCad skills only after the active project path and required KiCad installation state are clear.

## Safety

KiCad MCP Pro is an engineering assistant, not a manufacturing sign-off authority. ERC, DRC, DFM, fabrication exports, and all generated design changes require human engineering review.
