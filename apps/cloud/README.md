# KiCad MCP Pro Cloud service

This directory contains the existing cloud-side TypeScript application, now
maintained alongside the local Python KiCad MCP engine in the same repository.

**Role:** Browser identity, account/device pairing, MCP client authorization,
connection status and remote request routing. Engineering tools execute in the
local KiCad MCP engine; the cloud service does not store native KiCad project
files or provide an AI chat/model runtime.

## Remote AI client setup (development)

When Cloud identity is configured, signed-in users can open **AI apps**
for the exact `PUBLIC_ORIGIN/mcp` endpoint and current ChatGPT and Claude
setup links. The endpoint must be publicly reachable over HTTPS for hosted
AI clients; a localhost development URL cannot be used by a remote host.
Availability and OAuth registration support depend on the specific client
and its workspace configuration. Earlier notes reported signed native PCB writes from MCPJam and ChatGPT on a
disposable project. No dated evidence record for those runs is kept in this
repository, so they are not an acceptance claim. What a deployment can do is
shown by its own `/health` (`remoteConnector`, `nativeWriteReady`) and by the
`scopes_supported` of `/.well-known/oauth-protected-resource`: `projects:write`
is advertised only when native writes are configured. The generic MCP bridge
and its broader authoring tools have not completed live host-specific WRITE
acceptance. Claude and Gemini require separate
acceptance; automatic OAuth step-up support varies by host.

An account login authorizes only the Cloud account. The owner must also
grant that OAuth client access to an eligible project under **Projects**.
The Cloud portal does not store native KiCad project files or run an
arbitrary command shell. Its generic MCP bridge over the signed device session can proxy
owner-granted, project-scoped tools already registered by the **local** server
without duplicating each tool in Cloud. Existing account-free local MCP clients
remain supported.

### Use the existing local MCP tools through Cloud

This is a **generic transport**, not hundreds of hand-written Cloud tool wrappers.
Connect an updated local Connector and your AI client to the Cloud account:

1. Call `list_projects` to select the permitted project.
2. Call `local_mcp_catalog(project_id, offset=0)` to receive the current
   locally registered tool names, descriptions and original input schemas.
   Use `next_offset` for additional pages, or `tool_name` to look up one
   tool without scanning the whole catalog.
3. Call `local_mcp_read(project_id, tool_name, arguments)` for read tools or
   `local_mcp_write(project_id, tool_name, arguments)` for write tools. The
   supplied JSON arguments follow the original local tool's input schema. Output
   includes the underlying MCP tool result, not a synthetic Cloud substitute.
   An MCP tool error remains an error, and an ambiguous write outcome must
   be independently inspected before retrying.

The Cloud tool list intentionally offers these **three generic entrypoints**
rather than advertising hundreds of tools without a currently connected
owner project. The isolated device worker runs the installed local expert tool registry;
Cloud and the owner-controlled connector independently enforce Read/Edit
and native write permissions. Project switching, external absolute
filesystem paths, experimental and manufacturing / human-only operations are
**not** forwarded. Existing human approval rules for manufacturing remain in
place. Local filesystem locations are redacted from results; requested tool
content may still be returned to the authorized AI client. The full project
files and installed tool engines stay on the owner's computer.

Every mutation requires the live OAuth `projects:write` scope, a current
per-project **Edit** grant, an owner-started compatible foreground Connector, a current
signed Connector session, and a one-use write ticket sent on that session.
Read-only project grants never allow a mutation merely because a client has
cached older tool metadata. Old Connectors safely retain their existing
limited capabilities until updated; do not claim a live generic bridge
without a compatible signed owner session and deployed Cloud version.
The selected local folder must contain exactly one matching `.kicad_pro`
and its `.kicad_pcb` or `.kicad_sch`. The device worker initializes that
project locally for each call; ambiguous multiple-project folders fail
closed rather than switching to another project. Native `pcb_*` writes also
require the active KiCad PCB Editor to display that exact owner-approved
board; a different open board is never an authorized target.

### One access choice per AI app and project

1. On your computer, install the Windows app or run the current setup command
   from [Computers](https://kicad-mcp-pro.oaslananka.dev/devices). It installs
   or updates the Connector and starts the supported foreground session. Pair
   the device once in your browser, then use **Add project** under **Projects**
   to choose the local project.
2. Connect ChatGPT, Claude, or another OAuth-capable MCP client to the Cloud
   /mcp endpoint and authorize the account.
3. Under **Projects**, choose **Off**, **Read** or **Edit** for that project
   and app. The choice applies immediately. If Edit is disabled
   because the app has not approved projects:write, reconnect the app and
   authorize writing before selecting Edit. A write request with insufficient
   scope provides the standard MCP mcp/www_authenticate challenge; some hosts
   require a manual reconnection.

For the official Cloud, foreground Connectors allow editing by default;
`--read-only` turns that off. No key or separate native-write command is needed.
The Connector and Cloud must be updated together: older Connectors refuse the
current write ticket. Saved grants do not prove
that a local board is open or ready to edit.

The Cloud validates actual OAuth scopes and current project access for every
operation. The local Connector independently validates the one-use ticket,
project binding and deadline, and backs the project files up before each
change so that `kicad-mcp-pro cloud undo` can restore them.
The AI host controls its own action confirmations; Cloud does not ask for an
additional approval per edit. Off revokes that app's project grant. Stopping
the Connector disconnects the computer without removing its pairing or grants.
The managed background read-only path does not provide unattended editing.

## Cloud MCP capability discovery (bounded pilot)

Cloud exposes **list_project_capabilities** alongside the existing
**discover_project_workflow** endpoint. For one OAuth-client-granted project,
the new tool groups **only configured, registered Cloud read operations** into
project, schematic, pcb, and validation categories. It can filter a
category without sending local KiCad paths, schematics, or the entire local
expert tool catalog to an AI client.

A project grant is checked again on each request. Multiple granted projects
require explicit selection; foreign, revoked or unknown project IDs reveal no
categories. An offline Connector reports device_not_connected; an online
Connector reports owner_session_required, **not** an executable grant. The
actual read tool must independently verify owner/device/project authorization
before use. This pilot adds **one discovery tool**, not remote write access
or a promise that all local KiCad operations work through Cloud.

The stable category definitions and mapping for currently implemented Cloud
read tools are in src/cloud-capabilities.ts. Expand this surface only after
the corresponding local-adapter contract, input validation, version support,
live permission checks, and rollback/negative-case tests have passed. The
existing local KiCad capability catalog remains authoritative for local
engineering features; this Cloud registry describes only its verified
remotely callable subset, not a second full engineering engine.

## Cloud discovery follows a signed Connector claim

For a project already granted to the OAuth client, list_project_capabilities
and discover_project_workflow now restrict **configured Cloud read operations**
to those in the currently authenticated Connector's optional operation claim.
For example, a device advertising only project_summary will not advertise
native DRC or PCB reads in task/category discovery. Missing operation support
produces connector_operation_not_supported, distinct from a Cloud feature flag
being disabled. Project grants are still independently resolved on each call.

A legacy Connector that sends no claim keeps its previous configured
discovery view; a disconnected device remains clearly marked offline and
never becomes executable merely because an operation is listed. A claimed
revision is **not a trusted attestation of installed software** and does not
grant, activate, or validate actual KiCad commands. Read dispatch still
requires signed session, owner/client/project authorization and native
acceptance. The generic MCP tool list remains an API surface description,
not an assertion that every project can invoke every registered tool.

## Opt-in local capability revision announcement (development)

The existing signed Connector v1 WebSocket accepts an optional bounded
catalog object on its original device.hello frame. This contains the
generated **local registry SHA-256 revision**, schemaVersion 1.0.0 and at most
seven explicitly supported operations. It does **not** transmit KiCad
project paths, tool input schemas, design source or the full tool catalog.

The local Python transport sends this extension when
OutboundSessionOptions(advertise_catalog=True) is set (including managed
sessions with native DRC or the generic MCP bridge).
Default clients send the legacy, byte-compatible v1 hello. Cloud validates the
shape but **only attaches the claim to the device after both signed device and
session proofs succeed**. A claim can restrict an independently authorized
request, never expand OAuth grants, project access, allowed operations or
human approval. The claim is not an attestation that local binaries match its
digest; source/runtime compatibility and actual native read acceptance remain
separate requirements. Unknown revisions are not treated as automatic feature
enablement. No user-facing switch or production rollout is enabled here.

## Owner-managed read-only Connector (development; default OFF)

A separate, opt-in `CONNECTOR_MANAGED_READ_ENABLED=true` Cloud mode permits
serial `project_summary` reads over an authenticated device WebSocket, without
asking the owner to approve each read. It requires the existing signed WSS
transport, built-in identity and device pairing; it does **not** coexist with
the per-read approval or manual one-shot modes. It is not deployed by default.

The signed-in owner controls a separate per-project **Pause** / **Resume**
switch in the project options dialog under **Projects**. A new project starts
with the switch on. A project without a saved switch row counts as OFF for the
reads of this mode; enabling checks enrolled device and project ownership. The
usual OAuth client/project grant, access-token revocation and signed device session checks remain
mandatory **for every read**; disabling access discards in-flight results.
No arbitrary native commands, project content, local paths or private keys
cross this interface.

This is **Cloud-side protocol/owner-control groundwork**. A durable local
Connector with automatic reconnect, restart recovery and native current-device
acceptance is not yet complete. A Cloud test passing does not demonstrate an
end-to-end continuously running local client.

## Device connection status

The signed-in **Projects** page (`/projects`) is the default Cloud workspace
after sign-in. It holds **Add project**, project options (rename, pause/resume,
remove) and per-app access (**Off**, **Read**, **Edit**). Paired computers are
managed on **Computers** (`/devices`).

The signed-in **Computers** page shows whether each computer has a currently
authenticated, open Cloud Connector WebSocket session. It is scoped to the
current account, updates when the page is refreshed, and does not imply KiCad
GUI/IPC availability or permission to operate on a project. An enabled
computer with no open session is shown as **Offline** (revoked computers are
shown as **Disconnected**); if the Connector service is disabled, the portal
shows **Status unknown** rather than claiming a computer is online.
No database status table is required.

## One-command Cloud onboarding (after the unified CLI release)

Users can start with the existing KiCad MCP Pro installation rather than
manually copying OAuth keys or editing application configuration:

```sh
kicad-mcp-pro cloud login
kicad-mcp-pro cloud connect --alias "My workstation"
kicad-mcp-pro cloud status
# Optional, only after registering exactly one local project:
kicad-mcp-pro cloud enable
# Revoke local permission and stop the background service:
kicad-mcp-pro cloud disable
```

`cloud login` opens the **first-party website in the system browser** to
approve CLI management access and save a private owner management token. Use
`cloud login --web-only` to open `/sign-in` without storing a CLI token. Users
choose Google or GitHub if that provider has been configured in Cloud; first-time
social sign-in also creates the Cloud account. On headless/SSH
machines, use `cloud login --no-browser` and open the displayed HTTPS link on
the computer where you want to sign in.

`cloud connect` uses the existing five-minute, signed, one-use device
enrollment: it opens a first-party approval link; a signed-out browser can
complete Google/GitHub sign-in and return automatically to the exact pending
approval page in the **same tab**. The short visible pairing code is kept
temporarily in that tab's session storage, removed after use or expiry, and
never sent as an HTTP query, cookie, OAuth callback value or client secret.
The user must explicitly approve the matching code. The private device key
remains local. Interactive `cloud connect` enables the computer on approval so
it can connect right away; `--new-device` on macOS/Linux (and standalone
`cloud_pair`) leaves the newly paired device **disabled** by default. If a
browser blocks same-tab storage or the tab changes, restart pairing rather
than weakening approval checks.

`cloud enable` only starts the optional owner-managed read-only Connector
for one **already registered** project. It does not change the separate
per-project switch on the Cloud Projects page or grant any OAuth client
permission. The default local
MCP experience remains account-free and requires no Cloud sign-in.

For production operators, Google sign-in requires a complete
`GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` pair and Google provider
redirect registration; GitHub sign-in likewise requires its own complete
provider credentials. The UI lists only configured providers. No additional
identity provider or shared OAuth client is created for this flow.

## Windows desktop app

`packaging/windows` builds a per-user installer that needs no administrator and
no terminal. It ships its own Python, so it does not use, or get changed by,
packages installed elsewhere on the computer.

- First start: approve the computer in the browser; the app window shows the code.
- Projects: **Add project** on the Projects page opens a folder dialog here.
- The window shows the connection and the projects on this computer. It pauses
  and resumes the connection (the pause survives a restart), turns editing off
  and undoes the last remote edit. Closing it leaves the app in the tray; the
  automatic start at sign-in does not open it. It is drawn by the WebView2
  runtime of Windows from one local page. Without WebView2 the Projects page
  opens in the browser and the tray menu keeps the same actions.
- A project removed in Cloud no longer stops the app. If the computer was
  disconnected there, or a project folder was moved, the window says so and
  offers the next step.
- Uninstalling from Windows removes the files, the autostart entry and, if you
  agree, this computer's pairing and key. KiCad projects and backups stay. The
  Cloud entry is removed on the Computers page.

The installer is not signed yet, so Windows shows a warning. The
`Windows Desktop App` workflow installs and uninstalls it on a clean runner;
a real sign-in and edit from the installed app has not been run yet.

## Link a newly approved Cloud project to the owner's local KiCad folder

Cloud device pairing, Cloud project creation, and local project selection
are distinct steps. A signed-in owner opens **Computers** and,
under **Set up the Connector by hand**, copies the scoped
`kicad-mcp-pro cloud register-project ...` command displayed for the
specific already-enrolled device and registered project. This command
contains only opaque IDs, never OAuth tokens, device private keys or paths.

Run that command from **your own interactive terminal** using the current
CLI. It verifies the approved Ed25519 local key binding and existing one
owner-private project, shows which already-selected local folder will be
reused, and requires one explicit confirmation. On confirmation, it archives
the previous local project record in a 0700 owner-only directory and
activates a single new 0600 record. No private keys are regenerated or
deleted. A failure attempts to restore the old registration, and all
inconsistent or ambiguous input fails closed.

The command intentionally performs **no** Cloud API call, remote OAuth
approval, project or device enrollment, managed Connector startup,
project read or client grant. The provided project ID must be copied
from the owner's authenticated first-party Cloud page; it is not
independently verified via a browser session in the local CLI. Only the
already-approved device's origin, identity and signing key are checked.
Run `kicad-mcp-pro cloud status` afterwards: it should remain Off until
the user explicitly opts in with `cloud enable` and separately grants
Cloud project access. The Cloud switch and per-client authorization
continue to be required.

## Account deletion and blocking

Signed-in users can delete their own account at `/account/delete`. Service
owners (the verified addresses in `OWNER_ALLOWED_EMAILS`, also when
`OPEN_SIGN_UP=true` lets everyone sign in) can list, block,
unblock and delete other accounts under `/admin`; owner accounts are never a
target. Every check is server side, and blocking or deleting requires typing the
account e-mail.

- Blocking ends browser sessions and refuses new ones, rejects already issued
  access tokens, and revokes paired devices, AI connections, project grants and
  CLI tokens. Unblocking only lets the person sign in again.
- Deleting removes the account and the records it owns. The person can register
  again, so block an account that must stay out.
- No migration is needed. A block is a far-future `client_token_cutoffs` row for
  the reserved client id `*`. That row, holding only the opaque account id, is
  kept after deletion so already issued tokens stay refused.

## Portable Cloud deployment

Deploy on a selected owner-controlled Linux workstation or VPS using Docker
Compose, a directory-scoped Doppler service token and a dedicated Cloudflare
Tunnel. No public host ports, inbound deployment listener, or hosted admin
API are required. The Doppler target hostname and SHA-256 machine identity
must match the executing host. The public origin can remain unchanged when
the physical host changes.

Use the [portable deployment runbook](infra/PORTABLE-DEPLOY.md) for first
installation and [production operations](infra/PRODUCTION-DEPLOY.md) for
application upgrades, backups and recovery. Existing databases and connector
permissions are not recreated by ordinary updates. Never expose an empty
replacement database without explicit recovery authorization.

## Development

Use Node.js 26.15.1 by default; Node.js 24.24.0 is the verified LTS fallback.
Node.js 25 and older unpatched 24/26 releases are unsupported. From this directory:

```sh
npm ci
npm run check
```

The service has its own `package-lock.json` and can be tested or built without
installing the root Python application. Tests that need a PostgreSQL integration
fixture or an external host may be skipped locally; the integration and release
acceptance gates still apply.

Container builds use this directory as the context:

```sh
docker build -f Dockerfile .
```

The existing production service is **not** deployed from this directory merely
because the source was copied here. Switching the production build origin,
database migration ownership and public OAuth endpoint requires a separate,
verified cutover with rollback. Do not treat a local build as deployment
acceptance.

For task-first MCP discovery, `inspect_schematic` selects the schematic
counts tool only if the Cloud operation is enabled and the project grant
is current; it does not remotely list schematic symbols or net names.

For task-first MCP discovery, call `discover_project_workflow` with
`task=inspect_engine`, `check_project_files`, or `check_board_drc`.
The response identifies an actually enabled, project-granted Cloud MCP tool,
or reports the operation unavailable without invoking a local KiCad command.
It never exports raw local tool catalogs, filesystem paths or designs; any
returned operation still requires an explicit owner-started session and
normal project/device authorization. This is task guidance, not a generic
remote tool executor.

With exactly one accessible project, the Cloud MCP presence and DRC-count
pilot tools may omit `project_id`: the Cloud service resolves the sole granted
project and rechecks authorization before routing. If multiple projects are
granted, the AI client must call `list_projects` and supply an explicit
`project_id`. An absent or revoked grant never falls back to a local path.

The independent, default-off `get_project_schematic_counts` operation
uses the local project-bound `sch_get_population_status` MCP tool, but
returns **only** total components, populated, DNP, and BOM counts. The raw
symbol records, component references, local schematic file paths, and design
details remain on the user's machine. It requires the independent Cloud
`CONNECTOR_OPERATOR_SCHEMATIC_COUNTS_ENABLED` flag together with
`CONNECTOR_OPERATOR_ONESHOT_ENABLED`, plus a local owner-started
`--schematic-counts-once` foreground session. It cannot be authorized by
the engine-status, PCB-count, DRC, or presence-only operation.

The separate, default-off `get_project_board_counts` operation exposes
only numeric tracks, vias, footprints, zones, nets, and shapes plus the
`live-gui` or `file-backed` source label. It reuses the existing project-local
`pcb_get_board_summary` tool without forwarding its text, findings, file
paths or design contents. Cloud requires both `CONNECTOR_OPERATOR_ONESHOT_ENABLED`
and `CONNECTOR_OPERATOR_BOARD_COUNTS_ENABLED`; the local owner must start
`--board-counts-once` explicitly for that project. The engine-status,
presence and DRC grants do not authorize this operation.

The separately gated `get_project_engine_status` MCP tool is a manual
**one-shot** outbound Connector test. It requires both
`CONNECTOR_OPERATOR_ONESHOT_ENABLED=true` and
`CONNECTOR_OPERATOR_INSPECTION_ENABLED=true` on the Cloud service, plus a
locally initiated operator-approved `--inspection-once` session. It returns
only engine version, KiCad CLI/IPC availability and four typed
readiness flags (file-backed DRC/ERC and live PCB/schematic read) — never
the raw `kicad_get_server_info` result, native files or local paths.

This is not automatic remote KiCad editing or general MCP tool forwarding.
The existing project-presence and DRC-count-only consent paths cannot enable
this additional operation. Keep the feature off in existing production until
the reviewed connector/device acceptance and separate deployment cutover.

The local stdio/HTTP MCP engine and dashboard remain usable without a cloud
account. Keep project paths on-device and preserve the existing owner/device
authorization checks across remote connections.

### Reviewed independent MCP tool pilot (web-connected agents)

The default Cloud MCP keeps its existing signed Connector and legacy generic
bridge behavior. An **operator-only, default-off** pilot activates independent,
reviewable public MCP tools with original local JSON input schemas:

```text
CONNECTOR_MANAGED_READ_ENABLED=true
CONNECTOR_MANAGED_NATIVE_WRITE_ENABLED=true
CLOUD_MCP_DIRECT_TOOL_PILOT=true
```

The Cloud source is the generated local capability catalog at
`integrations/common/capability-catalog.json`. The small reviewed pilot
selection lives in `scripts/build_cloud_direct_tools.py`. Regenerate via
`pnpm cloud:direct-tools:build`; `pnpm cloud:direct-tools:check` rejects drift
whenever a selected tool changes or disappears. Newly added local tools are
candidates, **not** automatically made public; a reviewed selection is needed.
Only one MCP endpoint is used and no local KiCad implementation is duplicated.

The reviewed set has 29 read tools and 15 writes for everyday schematic, board
and library work, each with a title for agent settings. Every write was reviewed
for what it can touch: the selected project, and only files a backup covers.
Single live-board edits (move, track, via, delete) are not named tools, because
they need one KiCad commit; `pcb_save` works while the board is open. While the
pilot is on, the generic `local_mcp_*` gateway is not registered, so tools
outside the set are unavailable. Human-only, manufacturing and project-switching
operations are excluded. Each tool exposes its maturity and the generated
64-character
contract revision in `_meta`; the revision covers both the original local
schemas and Cloud's project selector schema.

The Cloud server lists its pilot tool contracts independently of whether the
owner's device is online. A call revalidates the actual client's OAuth scopes,
enabled project and Edit grant, checks the local signed catalog matches the
published name/mode/input schema, and delegates through the existing Connector.
The pilot requires managed native-write configuration and the database
preflight; startup fails closed if those gates are absent. A missing or older local contract fails with an actionable
error rather than trying a different local operation. Mutations continue to
require a one-use write ticket; timeouts are not safe to retry blindly.

When this pilot is on, the generic `local_mcp_catalog`, `local_mcp_read` and
`local_mcp_write` tools are hidden from the public MCP list so that publicly
visible operations are individually reviewable. The existing Cloud and native
local MCP remain unchanged when the pilot is off. The pilot is **not** certification of remote
authoring on any ChatGPT/Claude/Gemini web client. Do not enable it in production
or claim platform approval before host-specific native read/write and Plugin
metadata review acceptance. Human-only manufacturing and arbitrary filesystem
operations remain excluded.
