# OpenCode Integration

KiCad MCP Pro supports OpenCode as both an MCP client integration and a
maintainer-triggered pull-request repair agent.

## MCP quick start

```bash
uvx kicad-mcp-pro quickstart --agent opencode
```

On OpenCode 2.x, use the following minimal manual configuration (OpenCode
1.x uses `integrations/opencode/opencode.v1.example.json`, or set
`KICAD_MCP_OPENCODE_CONFIG_VERSION=1` when running `setup opencode`):

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "kicad": {
        "type": "local",
        "command": ["uvx", "kicad-mcp-pro", "--transport", "stdio"],
        "codemode": false,
        "environment": {
          "KICAD_MCP_PROJECT_DIR": ".",
          "KICAD_MCP_PROFILE": "default",
          "KICAD_MCP_OPERATING_MODE": "readonly"
        }
      }
    }
  }
}
```

OpenCode 2.x uses ordered `permissions` arrays and `agents` entries, not
the 1.x `permission`/`agent` maps. MCP tool names are prefixed by the
server name, so `kicad_*` applies to this server's tools:

```json
{
  "permissions": [
    {"action": "kicad_*", "resource": "*", "effect": "deny"},
    {"action": "edit", "resource": "*", "effect": "ask"},
    {"action": "shell", "resource": "*", "effect": "ask"}
  ],
  "agents": {
    "pcb-review": {
      "description": "KiCad PCB review and manufacturing readiness agent",
      "mode": "primary",
      "permissions": [
        {"action": "kicad_*", "resource": "*", "effect": "allow"},
        {"action": "edit", "resource": "*", "effect": "deny"},
        {"action": "shell", "resource": "*", "effect": "ask"}
      ]
    }
  }
}
```

## Verification

```bash
opencode mcp list
# If initially absent or pending, check again after startup settles:
opencode mcp list
# If still absent, inspect the actual loaded configuration:
opencode debug config
kicad-mcp-pro doctor
```

OpenCode 2.x can report `No MCP servers configured` on the first cold
status query even when `opencode debug config` shows the reviewed MCP entry.
In an isolated OpenCode 2.4.3 check the **same background service** reported
no server, then `pending`, then `connected` after startup settled
([scoped native observation](https://github.com/oaslananka/kicad-mcp-pro/issues/1219#issuecomment-7766895311)).
Recheck
`opencode mcp list` in that same project before treating the first response
as a missing configuration. Running separate `--standalone` calls creates
fresh instances and does not verify the same service's transition.

A `pending` server is **not** a confirmed MCP connection or a host tool
call. Wait for `connected` before claiming that the host discovered the
server. If the entry remains absent after startup, use `opencode debug config`
to check which file OpenCode loaded; it does not itself prove connectivity.
Only then consider `opencode reload` from the configured project while no
approval dialog or form is active; reload can cancel those interactions.
The experimental MCP registration API is not needed.

## Experimental plugin

An experimental OpenCode plugin is available at
`integrations/opencode/plugins/kicad-mcp-plugin/`. It provides diagnostics and
KiCad review helpers, but it is not required by the MCP configuration.
