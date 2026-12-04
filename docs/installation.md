# Installation

## Terminal CLI (recommended)

Use [uv](https://docs.astral.sh/uv/) for a standalone installation. It keeps
the MCP tool isolated from global Python packages and allows the package manager
to safely replace or remove it.

~~~powershell
uv tool install kicad-mcp-pro
kicad-mcp-pro --version
kicad-mcp-pro setup
kicad-mcp-pro doctor
~~~

The no-argument `setup` command starts the guided setup in an interactive
terminal. In scripts or noninteractive terminals, choose a client explicitly:
`kicad-mcp-pro setup --agent claude-code` (preview only by default).
Existing `setup claude-code`, `quickstart` and `init` commands remain supported.

### Check for updates and remove the CLI

~~~powershell
kicad-mcp-pro update check
kicad-mcp-pro update check --json
kicad-mcp-pro uninstall
~~~

`update` and `uninstall` **show the matching package-manager command** rather
than modifying or removing the active running CLI. For a `uv tool` installation:

~~~powershell
uv tool upgrade kicad-mcp-pro
uv tool uninstall kicad-mcp-pro
~~~

For a pip installation, `update` and `uninstall` show a conditional
`python -m pip` command tied to the active interpreter. The CLI **does not
guess that an unknown installation came from pip**: verify its launcher and
package manager before running a suggested command. No installation is
modified by these informational commands.

Do not mix `pip install` with `uv tool install` on the same executable PATH.
`doctor` warns about duplicate `kicad-mcp-pro` launchers before users upgrade
or remove the wrong installation. Package removal is separate from revoking
Cloud devices or removing KiCad MCP entries from independently owned AI-client
configuration files; it does not delete `.kicad_pro`/`.kicad_pcb` projects.

### Recover a damaged terminal installation

If the launcher exits with an import error (for example, missing
`cryptography.exceptions`), check that the selected launcher belongs to the
expected package manager (`Get-Command kicad-mcp-pro -All` on PowerShell,
`command -v kicad-mcp-pro` on POSIX). Close active KiCad MCP clients first.
For a uv-managed tool, use:

~~~powershell
uv tool upgrade --reinstall --no-cache kicad-mcp-pro
kicad-mcp-pro --version
kicad-mcp-pro doctor
~~~

This uses the existing tool's version constraints. A metadata dependency
check alone does not establish that installed files are present. The version
command can report the package version even when its server runtime is
unavailable; use `doctor` and a real MCP connection to confirm recovery.
Do not run the repair against another package manager's environment.

### One-command Cloud setup, update and repair

Choose the setup command for your computer on the
[Cloud Devices page](https://kicad-mcp-pro.oaslananka.dev/devices). On Windows, use PowerShell:

~~~powershell
irm https://raw.githubusercontent.com/oaslananka/kicad-mcp-pro/main/scripts/install-cloud.ps1 | iex
~~~

On macOS and Linux, use the local terminal:

~~~bash
curl -fsSL https://raw.githubusercontent.com/oaslananka/kicad-mcp-pro/main/scripts/install-cloud.sh | bash
~~~

Pair once, add the project from Devices, connect the AI app, then select
**Off**, **Read** or **Edit** for that project and app. Reuse the same setup
command to reconnect; existing valid pairing and access are preserved.
The current supported official foreground Connector prepares signed editing
automatically. If an AI app has not authorized writing in its OAuth connection,
it must authorize that scope before Edit is available. The AI app controls
its own tool confirmation prompts.

It checks or installs the `uv` package manager using a verified
release archive, then installs or upgrades the `kicad-mcp-pro` CLI inside a
dedicated `KiCadMCPPro` tool environment, separate from other Python tools.
It checks that
the installed executable starts, and tries one application-only reinstall if
the package manager or health probe detects damage. Then it starts the
foreground Cloud Connector. The same command can be reused for reconnecting;
an already registered device is not deliberately paired again. If that
dedicated Connector is already running, the command leaves the running
environment alone and does not start a duplicate session. Windows file locks
are never bypassed by forcibly ending the user's Connector.

The installer does **not** remove KiCad projects, recreate Cloud identity,
reset owner permissions or repair arbitrary OS/KiCad, third-party Python,
firewall or OAuth problems.
A stale executable on PATH that fails with
`ModuleNotFoundError: No module named 'kicad_mcp'` may belong to a separate,
broken Python or uv environment. The guided Windows script uses a dedicated
managed installation instead of deleting or overwriting that old executable.
Use the provided PowerShell command to reach the managed Connector, and inspect
the old install later only after confirming no process is using it. Do not
remove Cloud keys, recreate device identity or re-grant clients to repair a
local Python launcher.

Browser-based account/device authorization and owner-granted write access
remain intentional security steps. If the package
registry is unavailable or the Connector cannot establish a valid owner session,
the command reports failure rather than claiming readiness. If multiple
independent `pip`/`pipx`/`uv` installations are on PATH, the launcher
invokes the verified dedicated executable directly instead of overwriting those
installations. It does not automatically repair unrelated legacy installations
already in use; that must wait until their owning process exits.

**Windows Cloud status:** The CLI can be used locally without any Cloud account.
On releases lacking native Windows owner-private device registration and the
Windows Connector service, `cloud setup` declines early rather than creating a
partial pairing or claiming that the Cloud owner denied approval. Check the
release notes for native Windows Cloud support before attempting pairing.


### Foreground Cloud connection on Linux and macOS

In a release supporting POSIX foreground connections, start the installed CLI
from an interactive owner terminal:

~~~bash
kicad-mcp-pro cloud
~~~

To choose a specific local KiCad folder when first registering, use
`kicad-mcp-pro cloud setup --browse` (native macOS folder picker, or a supported
Linux desktop picker). If no desktop picker is available, supply
`kicad-mcp-pro cloud setup --project-dir /path/to/project`. Explicitly choosing a
different folder from the existing registration refuses to connect the old project
silently; check `cloud status` and use an owner-approved project-switching flow.

On a fresh installation, select a KiCad project and approve the device in the
signed-in Cloud browser. A registered device reuses its existing identity and
project registration. While the owner-operated foreground Connector is running,
**Add project** on the Cloud Devices page can request the local macOS/Linux
folder picker. Only local display names and opaque selection tokens are returned
by the chooser; a headless service cannot open an owner dialog, and merely
choosing a folder does not grant AI-client access. Keep the terminal open;
`Connected` indicates a verified session, not merely a paired device. Press Ctrl+C to disconnect, or run
`kicad-mcp-pro cloud disable` from another terminal. Check local state with
`kicad-mcp-pro cloud status`. Stopping the session does not delete a project or
revoke its server-side grants.

The current official foreground path supports signed editing when the Cloud
project has an Edit grant, the AI app has the required OAuth scope and local
KiCad supports the operation. It does not enable a persistent background
writer. Linux's explicit read-only background service
is a separate lifecycle: disable it before starting foreground. macOS requires
an interactive terminal and does not use systemd. If pairing keys remain but
there is no valid project registration, the CLI refuses implicit new pairing;
inspect the registration with `cloud status`, then retry `cloud` or run `cloud setup`
in your own terminal. A single verified device key and matching owner binding can be
reused after selecting a project and explicitly accepting that registration
may reactivate device and managed read access. Ambiguous, invalid or foreign
keys remain untouched. Do not delete keys or request `--new-device` just to
reconnect an existing device.

### Reconnect an existing Cloud workspace

The signed-in [Cloud Account overview](https://kicad-mcp-pro.oaslananka.dev/account)
distinguishes **paired devices** and saved project permissions from **currently
connected Connector sessions**. A saved read grant is not proof that its
computer is online. If the overview says to reconnect, open
[Devices](https://kicad-mcp-pro.oaslananka.dev/devices#reconnect-computer)
and restart the Connector on the **computer that owns the project**, using
the matching Windows or POSIX instructions above. Existing valid device and
project records should be reused; do not delete the device, request a new key,
or broaden an AI client's permission merely to recover the connection.

When a computer returns online, select **Refresh connection status** on the
Account page. If another computer is online but the registered project belongs
to an offline device, the project is still unavailable until its own Connector
returns. If live presence cannot be checked, the overview directs you to
inspect Devices instead of asserting a connected state. These indicators
describe Cloud Connector presence, not native KiCad availability, DRC/ERC
results, or permission to edit design files.

## Local HTTP server (no desktop application)

Install or run the Python MCP server. The local browser dashboard and Streamable
HTTP transport remain supported without Tauri or an installer.

~~~powershell
uvx kicad-mcp-pro --transport streamable-http --host 127.0.0.1 --port 3334
~~~

Enter `http://127.0.0.1:3334/mcp` in a Streamable HTTP-capable AI client.
Use the loopback address unless you have intentionally configured
authentication and an HTTPS reverse proxy for remote access.

To open the owner-only setup dashboard instead:

~~~powershell
uvx kicad-mcp-pro dashboard --host 127.0.0.1 --port 3334 --open
~~~

The dashboard opens in a normal browser at `http://127.0.0.1:3334/ui`.
Its **Browse** action uses the local owner-only, CSRF-protected HTTP API
to open the operating system's folder chooser. Choosing a folder does not
by itself share a KiCad project or authorize an AI client.

### Optional Cloud access

Open [KiCad MCP Cloud](https://kicad-mcp-pro.oaslananka.dev/) only when
remote AI access is needed. Account sign-in, device pairing, Connector
availability, and each per-project AI-client grant are separate.
Cloud's HTTPS Streamable MCP endpoint is `/mcp`; neither signing in nor
pairing shares project files automatically.

Historic Tauri GUI releases remain archival GitHub artifacts but the desktop
application and GUI release family are retired from future development.

## Disconnect, cleanup and uninstall

Local use does not require a Cloud account. To stop remote sharing, first
disable the relevant Cloud connector and revoke the computer or AI client's
project permission in the authenticated Cloud workspace. **Signing out, local
settings cleanup and OS uninstall do not prove server-side revocation.**
When offline, review and revoke remote access later in the Cloud account.

The local web dashboard's **Maintenance** view offers preview and explicit
confirmation before removing application-owned connector settings and owned
AI-client configuration entries. Only unchanged, fingerprint-verified entries
are eligible for automatic removal; an edited or legacy-unverified entry is
preserved and reported for manual review. User project files, KiCad itself,
other AI MCP servers, shared Python and user-wide caches are never bulk-deleted.

For a current CLI installation, remove the package using its confirmed
package manager (uv tool or the active pip environment), as explained
above. If you still have a retired desktop installer, remove it through
your operating system's application manager. Neither action revokes Cloud
access: verify the actual Connector and project-grant state after removal.

## Web Dashboard

The dashboard runs in your normal browser and needs no desktop application:

```bash
kicad-mcp-pro dashboard --open
# http://127.0.0.1:3334/ui
```

`dashboard --host` accepts only a loopback host; use the server HTTP mode behind
TLS for remote access. `--port` (default `3334`) and `--mode` set the bind port
and the operating mode for the session.

The single-page UI has these views:

- **Dashboard** — server profile, operating mode, transport, host/port, uptime;
  KiCad CLI path, version, and IPC status; active project directory, PCB, and
  schematic paths; a health checklist with an overall verdict; start/stop/restart
  and status-refresh quick actions; and the recent tool-call list.
- **Logs** — an SSE live log viewer with level filters, search, download, and clear.
- **Tools** — the MCP tool catalog with search and category filter. Selecting a
  tool shows its schema, and **Test** runs that tool against the active project.
- **Preview** — schematic render artifacts. It is empty until you run
  `sch_live_preview` to generate one.
- **Settings** — edits KiCad path, transport, host, port, profile, log level, and
  operating mode (changes apply after restart), and exports a ready-to-paste MCP
  client config for Claude Desktop, Cursor, VS Code, Windsurf, or Zed.
- **Setup**: a five-step wizard for KiCad detection, local project selection,
  transport, and guided AI-client configuration. Claude Desktop, Cursor, VS Code
  and Windsurf use preview plus explicit apply to preserve unrelated MCP
  entries and back up existing settings. Other clients retain manual snippet
  export. Saving a client configuration does not prove the AI host is connected:
  verify a real MCP read in the client before declaring it ready.

The dashboard reads project and KiCad state; it does not run ERC or DRC itself.
Run `run_erc()`, `run_drc()`, or `validate_design()` from your MCP client and
review the reported findings there.

## Recommended
```bash
uvx kicad-mcp-pro
```

## Package install
```bash
pip install kicad-mcp-pro
```

## HTTP support
```bash
pip install "kicad-mcp-pro[http]"
```

After installation, add the server to your MCP client. See
[Client Configuration](client-configuration.md) for VS Code, Codex, Claude, Cursor,
Gemini CLI, and generic MCP client examples.

## Source development checkout

Published-package installation above is separate from contributor setup. On a
supported Linux development host, prepare a clone with the repository-owned
bootstrap:

```bash
./scripts/bootstrap-dev.sh
source .dev-env.sh
pnpm run dev:doctor -- --ci
```

The bootstrap uses reviewed versions and checksums and keeps tools and caches
inside the checkout. See [Reproducible development bootstrap](development/reproducible-bootstrap.md)
for supported hosts, `--core-only`, verification, cleanup, checksum recovery,
and the distinction between headless KiCad CLI and a live GUI/IPC session.
