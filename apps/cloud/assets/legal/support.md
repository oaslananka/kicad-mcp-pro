## Get help

| You need | Where |
|---|---|
| Account, sign-in or data request | [info@oaslananka.dev](mailto:info@oaslananka.dev) |
| Bug report | [GitHub issues](https://github.com/oaslananka/kicad-mcp-pro/issues) |
| Usage question or idea | [GitHub Discussions](https://github.com/oaslananka/kicad-mcp-pro/discussions) |
| Security problem | [Private security advisory](https://github.com/oaslananka/kicad-mcp-pro/security/advisories/new) |

GitHub issues and discussions are public. Remove tokens, private board data, customer names and local paths before posting. Include your operating system, KiCad version, Connector version, AI application, the time of the problem and the error text.

Support is provided by one maintainer on a best-effort basis.

The [setup guide](https://oaslananka.github.io/kicad-mcp-pro/cloud/getting-started/) covers the first steps, example questions and common error messages.

## Common tasks

**Undo a remote edit.** Stop the agent and close the project in KiCad. In the Windows app, choose **Undo** next to the last edit. In a terminal, run `kicad-mcp-pro cloud undo`. Check the listed files before confirming. For unsaved changes in an open KiCad window, use KiCad's own Undo (Ctrl+Z).

**Stop remote access now.** In the Windows app, choose **Pause**. In a terminal, press Ctrl+C in the Connector window.

**Stay connected without editing.** In the Windows app, turn off **Allow editing**. In a terminal, start the Connector with `--read-only`.

**Change what a project allows.** Open [Projects](/projects) and choose Off, Read or Edit for each app.

**Disconnect an AI application.** Open [AI apps](/connections).

**See what was called.** Open [Activity](/usage).

**The computer will not pair again (Windows).** Run `kicad-mcp-pro cloud reset-pairing` in a terminal, then pair again.

**Delete your account.** Open [Delete account](/account/delete). The [Privacy Policy](/privacy) explains what is removed.
