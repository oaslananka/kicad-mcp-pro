# Configuration

Configuration is resolved in this order:

1. CLI arguments
2. Explicit process environment variables
3. Trusted user configuration at `~/.config/kicad-mcp-pro/config.toml`
4. Built-in defaults

**Security:** A KiCad project and its working directory are untrusted inputs.
The server never auto-loads an .env file from that directory. A cloned
repository's .env cannot configure the KiCad CLI executable, privileges,
tokens, or third-party sourcing credentials. Set credentials in your MCP client
launcher or another **operator-controlled process environment**, not in a file
committed beside the PCB. When setting KICAD_MCP_KICAD_CLI or KICAD_CLI_PATH,
use an **absolute path** to the installed KiCad executable **outside the active
project directory**, not a project-relative path. Automatic discovery ignores
executables from the server's working directory (including Windows' implicit
current-directory lookup) and only accepts absolute installed paths from PATH.
If KiCad is not installed, the CLI is reported unavailable rather than invoking
a same-named project file. Trusted Python callers can opt into an explicitly
named _env_file if needed.

The active project can also be changed at runtime with `kicad_set_project()`
in a dedicated local `stdio` MCP process.

**One active project per server process:** project selection is process-wide,
not scoped to an HTTP request or MCP session. A shared Streamable HTTP server
pins the selected project at the first tool call. Calls to
`kicad_set_project` and `kicad_create_new_project` over that HTTP endpoint
are rejected, and the browser dashboard cannot change the active project's
paths after an HTTP tool call has started. A change made outside the dashboard
is detected and later HTTP calls fail rather than silently targeting it.

Choose the project before connecting HTTP clients, or restart the HTTP server
to select another project. For independent projects or users, launch separate
MCP processes (the generated local client configurations already launch
dedicated `stdio` instances). This interim binding does **not** provide
multiple independently selectable projects inside one shared HTTP process;
do not use it as a multi-tenant KiCad editing engine.

The local dashboard remembers the last valid folder explicitly chosen with
**Use project**. After a restart with no configured active project, it offers
that folder in the project field. Choose **Use project** again to open it,
or **Browse** for another folder. This convenience record lives in the local
user configuration directory; it does not change CLI/environment precedence,
activate a project automatically, or grant Cloud/AI access. A missing, moved,
or invalid project must be selected again. If the preference cannot be saved,
the current local selection remains usable.

The internal `project.stdio_worker` helper supports a different approach:
trusted local code can map approved opaque project identifiers to separate
`stdio` MCP worker processes. Each process keeps its own project and
read-only tool settings, without changing the shared HTTP server's state.
The initial worker interface exposes only a bounded local inspection surface;
it is **not** a remotely accessible Connector or general Cloud tool dispatcher.
Remote identity, current grants and operation permissions must be validated
before any future integration, and raw local project paths must not be
forwarded to Cloud.

The local `cloud_project_worker_bridge` accepts an already verified
device/project/session binding and owner-approved project directory, and
rechecks grants before/after bounded read-only MCP inspection. Its distinct
`project_worker_inspection` capability is **not issued** by the existing
one-shot Cloud Connector: the current `project_summary` and `run_drc`
permissions cannot enable it. The bridge has no WebSocket listener or independent authorization endpoint.
The Cloud Connector now has an independently opt-in one-shot
`get_project_engine_status` tool using the bridge and an owner-started local
`--inspection-once` client. The response is restricted to engine version
and boolean CLI/IPC availability plus four bounded read capability flags
(file-backed DRC/ERC and live PCB/schematic read). Raw MCP output,
filesystem data, project files and local paths remain on the device.
All other project tools remain local and unexposed by this Cloud operation.

## Operating Modes

`KICAD_MCP_OPERATING_MODE` controls the risk level of the advertised and executable
tool surface. It is applied after the server profile, so a profile can narrow categories
while the operating mode still blocks unsafe calls.

| Mode | Tool surface |
| ---- | ------------ |
| `readonly` | Default. Project, schematic, PCB, DRC/ERC, BOM, netlist, and source-safe export inspection. |
| `write` | `readonly` plus controlled schematic and PCB source modifications and save operations. |
| `manufacturing` | `readonly` plus manufacturing package and handoff workflows. General schematic/PCB write tools stay hidden. |
| `experimental` | Full opt-in surface including write, manufacturing, routing, tuning, and unstable tools. |

Fabrication exports (Gerber, drill, IPC-2581, ODB++, pick-and-place, GenCAD and
IPC-D-356) require manufacturing or experimental mode. Source-safe BOM, netlist
and PDF inspection remain available in readonly mode. Both manufacturing package
entry points additionally require a passing project gate and bound human approval.
The tray's Gerber command also requires manufacturing or experimental mode;
it is a low-level debug export, not a gated production handoff.

Equivalent CLI usage:

```bash
kicad-mcp-pro --mode readonly
kicad-mcp-pro serve --mode write
kicad-mcp-pro tools list --mode manufacturing
```

The legacy `--experimental` flag remains accepted and maps to `--mode experimental`
when no explicit mode is supplied. `kicad_get_server_info` reports the active mode,
the default mode, and structured per-tool mode availability so clients can disable
features before invoking blocked tools.

### Profile and mode together

`KICAD_MCP_PROFILE` selects the profile (`--profile` on the CLI); `KICAD_MCP_OPERATING_MODE`
selects the mode. They are independent gates applied in that order: the profile narrows the
registered categories, then the mode blocks calls above the active risk level. A profile that
includes write categories still executes nothing while the mode stays at the `readonly` default.
Pair them deliberately — for example `KICAD_MCP_PROFILE=pcb_layout` with
`KICAD_MCP_OPERATING_MODE=experimental` for layout and routing work, or `build` with `write` for
bounded edits. An unrecognized profile name fails closed to `default`/readonly rather than
exposing the complete catalog. See [Progressive-Disclosure Profiles](agents/progressive-disclosure.md)
and [Toolset Profiles](agents/toolsets.md) for the profile names and their paired modes.

## CLI Diagnostics

```bash
kicad-mcp-pro health --json
kicad-mcp-pro doctor --json
kicad-mcp-pro doctor --json --bundle ./mcp-debug.zip
kicad-mcp-pro version --json
```

`health --json` is a fast install/configuration check and does not require a
running KiCad IPC server. `doctor --json` adds deeper KiCad CLI and IPC probes
but reports unavailable KiCad as a degraded diagnostic state instead of printing
a stack trace. The doctor JSON is schema-validated before it is printed and
includes active project paths, transport host/port/mount settings, stateful HTTP
mode, tool and category counts, a capability summary, live GUI context
availability, and redacted recent diagnostic errors. `--bundle` writes a
redacted zip with `doctor.json`, the generated JSON schema, safe environment
metadata, and a README; it never includes plaintext tokens or credentials.

## Environment Aliases

Existing `KICAD_MCP_*` variables continue to work. The server also accepts these
interop aliases for launchers and editors:

| Alias                         | Internal field                        |
| ----------------------------- | ------------------------------------- |
| `KICAD_API_TOKEN`             | KiCad IPC token                       |
| `KICAD_API_SOCKET`            | KiCad IPC endpoint URI or socket path |
| `KICAD_CLI_PATH`              | `kicad-cli` path                      |
| `KICAD_MCP_NGSPICE_CLI`       | `ngspice` path                        |
| `KICAD_MCP_NGSPICE_MODEL_ROOTS` | JSON list of absolute owner-approved model directories (default `[]`) |
| `KICAD_MCP_NGSPICE_ISOLATION` | `trusted-local` (default) or `linux-isolated` (Linux only; no fallback) |
| `KICAD_MCP_PHYSICS_SOLVER_MANIFEST` | Optional canonical absolute operator-owned manifest for [bounded reference physics](workflows/spice-simulation.md#bounded-reference-physics) |
| `KICAD_MCP_BOARDREADYOPS_CLI` | Absolute path of an installed [BoardReadyOps](workflows/boardreadyops.md), outside the project |
| `KICAD_MCP_BOARDREADYOPS_TIMEOUT_SEC` | Seconds until a BoardReadyOps check is stopped (default `300`) |
| `KICAD_MCP_TIMEOUT_MS`        | IPC timeout in milliseconds           |
| `KICAD_MCP_RETRIES`           | IPC connection retries                |
| `KICAD_MCP_HEADLESS`          | Headless preference                   |
| `KICAD_MCP_WORKSPACE_ROOT`    | Workspace root for path safety        |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OpenTelemetry OTLP collector endpoint |
| `OTEL_EXPORTER_OTLP_HEADERS`  | OpenTelemetry OTLP exporter headers   |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` or `grpc`             |
| `OTEL_SERVICE_NAME`           | OpenTelemetry service name            |

Diagnostics only report whether tokens are configured. Token values are never
printed.


## Schematic Grid Defaults

Schematic write tools keep snapping enabled by default and use a 1.27 mm / 50 mil grid. This matches common KiCad library symbols, including `Device:R`, whose pins may not land cleanly on a 2.54 mm / 100 mil grid when the symbol body is centered. Agents should prefer the default snapped behavior instead of disabling snap globally.

Set `KICAD_MCP_SCHEMATIC_GRID_MM` before server startup to override the schematic snap grid for a project or launcher:

```bash
KICAD_MCP_SCHEMATIC_GRID_MM=1.27
```

Invalid, zero, negative, or unreasonably large values fall back to the built-in 1.27 mm default. PCB placement grid defaults are independent and are not changed by this setting.

## KiCad IPC Capability Discovery

`kicad_get_server_info` reports the live IPC state that MCP clients use to gate
editing workflows. The contract includes the resolved IPC endpoint source,
KiCad IPC/API version, live PCB and schematic context flags, and a
`liveEditingTools` map for the OASLANA-119 tool names. When KiCad IPC is
unavailable, live editing tools are hidden from MCP tool discovery while
file-backed read, write, DRC, ERC, and export operations remain available when
their CLI/project prerequisites are satisfied. A tool in the `liveEditingTools`
map that only writes project files, such as `pcb_set_design_rules`, stays listed.

### Live-board versus file-backed validation

Two validation paths exist and they do not have the same capabilities:

- **File-backed** operations parse the `.kicad_pcb`, `.kicad_sch`, and project
  files on disk and run through `kicad-cli` where supported. DRC, ERC, BOM,
  netlist, board statistics, and exports work without a running KiCad, so they
  stay available in headless and CI contexts (reported as `fileBackedDrc`,
  `fileBackedErc`, and `fileBackedExports`).
- **Live-board** operations act on the board open in a running KiCad editor over
  IPC. They read and mutate the in-memory board, so they can see unsaved edits
  and can apply changes transactionally (reported as `livePcbRead`/`livePcbWrite`
  and `liveSchematicRead`/`liveSchematicWrite`).

Choose the path the task actually needs. File-backed results describe the saved
project and are the evidence to record for review; live-board results reflect
whatever the editor currently holds, including unsaved work. When IPC is down,
fall back to file-backed checks and report that live validation was unavailable
instead of assuming a live result.

For external KiCad plugin launchers, `KICAD_API_SOCKET` and `KICAD_API_TOKEN`
are accepted alongside the `KICAD_MCP_*` equivalents. Explicit IPC endpoints
may be NNG URIs such as `ipc:///tmp/kicad/api.sock`,
`ipc://C:\Users\Admin\AppData\Local\Temp\kicad\api.sock`, or
`tcp://127.0.0.1:4242`. URI values are passed to kipy unchanged. Plain filesystem
paths are expanded in configuration and prefixed with `ipc://` at the kipy
connection boundary (for example, `/tmp/kicad/api.sock` becomes
`ipc:///tmp/kicad/api.sock`). Leave the socket setting unset to use kipy's
platform-default discovery.

## Structured Logging

The server writes text logs to stderr by default. Use JSON Lines when logs need
to be parsed by an MCP client, CI collector, or operator tool:

```bash
kicad-mcp-pro --log-format json
kicad-mcp-pro serve --log-level warn --log-format json --log-file ./kicad-mcp-pro.log
```

`--log-format` accepts `text` or `json`; `console` remains a compatibility alias
for existing launchers. `--log-level` accepts `debug`, `info`, `warn`,
`warning`, `error`, and `critical`. The same controls are available as
`KICAD_MCP_LOG_LEVEL`, `KICAD_MCP_LOG_FORMAT`, and `KICAD_MCP_LOG_FILE`.
File logging rotates by size with bounded retention. Configure the default
5,000,000 byte limit and three retained backups through
`KICAD_MCP_LOG_MAX_BYTES` and `KICAD_MCP_LOG_BACKUP_COUNT`.

At DEBUG level, high-volume per-item index and insertion traces from the
schematic dependency are suppressed by default. To include these exact
diagnostic events during troubleshooting, explicitly set
`KICAD_MCP_LOG_SCHEMATIC_ITEM_DETAILS=true` alongside
`KICAD_MCP_LOG_LEVEL=DEBUG`. Other debug events, warnings, errors and tool
audit records are unaffected.

JSON log records always carry `ts`, `level`, `event`, `request_id`,
`mcp_session_id`, `tool`, `latency_ms`, and `error` fields. Tool calls emit
entry and exit events; Streamable HTTP logs initialize, session creation, and
session destruction lifecycle events. KiCad path fields, secret-like fields, and
oversized payload text are redacted before records reach stderr or rotated log
files. Structured errors include type and message by default; stack output is
limited to debug logging.

## OpenTelemetry

OpenTelemetry is disabled by default. It is enabled when
`OTEL_EXPORTER_OTLP_ENDPOINT` is set or when the server is started with
`--telemetry`:

```bash
OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318 kicad-mcp-pro --telemetry
```

The exporter supports OTLP/HTTP and OTLP/gRPC through
`OTEL_EXPORTER_OTLP_PROTOCOL`:

```bash
OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
OTEL_EXPORTER_OTLP_PROTOCOL=grpc
```

Set `OTEL_EXPORTER_OTLP_HEADERS` for collector authentication and
`OTEL_SERVICE_NAME` to override the default `kicad-mcp-pro` service name. The
same opt-in switch is available as `KICAD_MCP_TELEMETRY_ENABLED=true` for
launchers that cannot pass CLI flags.

If telemetry is enabled without an explicit endpoint, the server uses local
collector defaults: `http://127.0.0.1:4318` for OTLP/HTTP and
`http://127.0.0.1:4317` for OTLP/gRPC. No third-party endpoint is enabled by
default. Set `KICAD_MCP_TELEMETRY_BUFFER_MAX_EVENTS` to control the bounded
redacted event buffer; the default is `100`, and `0` disables the buffer.

The server emits spans for MCP request handling, MCP tool calls, KiCad CLI
subprocess execution, and file-backed PCB parsing. It also emits these metrics:

| Metric                        | Labels              |
| ----------------------------- | ------------------- |
| `mcp_tool_invocations_total`  | `tool`, `status`    |
| `mcp_tool_duration_seconds`   | `tool`              |
| `mcp_session_active`          | none                |
| `kicad_cli_invocations_total` | `command`, `status` |
| `kicad_cli_duration_seconds`  | `command`           |

Telemetry attributes intentionally avoid project paths, board contents,
schematic contents, CLI output, request arguments, and collector headers.

## Workspace Safety

When `KICAD_MCP_WORKSPACE_ROOT` is set, project artifact reads and writes must
stay under that root. Without an explicit workspace root, the active project root
is used for normal project artifacts and the current working directory is the
fallback before a project is selected.

### Local MCP Inspector

Run `kicad-mcp-pro inspect` to start a loopback-only Streamable HTTP server.
The CLI prints the official local Inspector command for a separate terminal.
This keeps package installation and execution an explicit operator choice.
The server does not grant a public Inspector origin access to local MCP.

### Interactive setup

`kicad-mcp-pro init --interactive` stores the selected CLI path, transport and port
in the trusted runtime TOML file above. Existing unrelated settings are preserved;
complex or protected HTTP configurations require manual editing. Stdio is the
recommended local client transport. For HTTP clients, start the loopback server
using the command shown by the wizard before connecting to the selected endpoint.
