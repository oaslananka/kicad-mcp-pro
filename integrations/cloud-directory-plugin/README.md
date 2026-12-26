# Design Tools for KiCad: directory package (not submitted)

The hosted connector at `https://kicad-mcp-pro.oaslananka.dev/mcp`, packaged
for the ChatGPT and Claude plugin directories. It is separate from the root
`plugin.json` and `mcp.json`, which install the local server over stdio.

| Host | Files |
| --- | --- |
| ChatGPT | `plugin.json`, `mcp.json`, `assets/`, `skills/` |
| Claude plugin | `.claude-plugin/plugin.json`, `.mcp.json`, `skills/` |

Claude can also list the connector alone, which is the simpler first step.

## Build the archives

```bash
python scripts/build_cloud_plugin_archives.py
```

The script checks the listing limits, then writes one ZIP for each host to
`dist/cloud-plugin`. It contacts nothing.

## Rules

- Never put reviewer credentials, tokens or private board files in the package.
  Reviewer access belongs in the review form of the platform.
- Users sign in with Google or GitHub only. The one exception is the temporary
  review sign-in for a single demo account; it is off by default. See
  `docs/submission/chatgpt-cloud-listing.md`.
- Editing is offered, but the user turns it on for each project. The service
  enforces that choice, not this package.
- The package sells nothing and links to no paid plan. The ChatGPT rules do not
  allow a plugin to sell subscriptions or digital goods.

The remaining steps are in `docs/submission/chatgpt-cloud-listing.md` and
`docs/submission/claude-cloud-listing.md`.
