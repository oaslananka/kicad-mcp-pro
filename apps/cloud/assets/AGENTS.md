# KiCad MCP Cloud — public agent integration guidance

## Overview
Use the HTTPS MCP endpoint and standard OAuth discovery to use only the KiCad projects the owner grants. The client cannot execute arbitrary commands. It can change a project only when the owner chose Edit for it.

## Installation

On Windows, the owner installs the [Windows app](https://kicad-mcp-pro.oaslananka.dev/download/windows).
On macOS and Linux, the owner runs `kicad-mcp-pro cloud connect` in a local terminal. On first use, choose a
KiCad project folder in the native Explorer dialog and approve browser pairing.
Keep the terminal open while using Cloud; new project selection uses the same
signed foreground device and does not upload local paths or files.
Project paths and KiCad files are not uploaded by this setup guidance.

## Configuration

Connect a compatible AI client to the HTTPS MCP endpoint below.
Use OAuth Protected Resource Metadata to discover its authorization server
and PKCE S256; request `projects:read`, and `projects:write` only when the user wants edits.
The owner must separately grant that client access to a specific project.

## Usage examples

After OAuth, use `get_service_status` to inspect which hosted features exist.
Use `list_devices` and `list_projects` to discover only granted device and
project aliases. Empty lists mean there is no active client-specific grant.
Do not infer that KiCad is running, an edit is authorized or a design has passed
ERC/DRC from a connected session.

## Discovery
- MCP: https://kicad-mcp-pro.oaslananka.dev/mcp
- OAuth Protected Resource: https://kicad-mcp-pro.oaslananka.dev/.well-known/oauth-protected-resource
- Public docs: https://oaslananka.github.io/kicad-mcp-pro/
- Privacy: https://kicad-mcp-pro.oaslananka.dev/privacy

## Access boundaries
A signed-in Cloud account, a paired local device, and an OAuth client grant are separate approvals. Never assume one authorizes the others. Use only the tools the server lists, and do not request unrestricted filesystem access.

## Safety and failure
If the device or project is absent, or OAuth authorization is denied, report the condition. Never work around project isolation, request provider secrets, send project files externally, or claim completed PCB validation based on metadata alone.
