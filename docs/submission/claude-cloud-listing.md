# Claude directory listing for the hosted Cloud connector

**Status: prepared, not submitted.** These are the field values and test cases
for listing the hosted connector as a single remote MCP server. The local
stdio server has its own page, [`anthropic-directory.md`](anthropic-directory.md).
Read the current directory requirements again on the day of submission.

The owner submits it at `https://claude.ai/directory/manage` (**Submit new**,
then **MCP connector**) from their own account and answers the acknowledgments
there. Do not put credentials in the portal. If a reviewer asks for test access
by e-mail, use the review account described in
[the ChatGPT listing](chatgpt-cloud-listing.md#review-account). Record the result only in
[`docs/public-listing.md`](../public-listing.md).

## Listing fields

| Field | Value |
| --- | --- |
| Name | KiCad MCP Pro |
| URL slug (cannot be changed later) | `kicad-mcp-pro` |
| Server URL | `https://kicad-mcp-pro.oaslananka.dev/mcp` |
| Transport | Streamable HTTP |
| Authentication | OAuth 2.1 with PKCE; sign-in with Google or GitHub, plus a [temporary review sign-in](chatgpt-cloud-listing.md#temporary-review-sign-in) on request |
| Short description | Check and edit KiCad schematics and boards on your own computer. |
| Category | Electronics design, or Developer tools if that is not offered |
| Website | `https://kicad-mcp-pro.oaslananka.dev/` |
| Documentation | `https://oaslananka.github.io/kicad-mcp-pro` |
| Privacy policy | `https://kicad-mcp-pro.oaslananka.dev/privacy` |
| Terms | `https://kicad-mcp-pro.oaslananka.dev/terms` |
| Support | `https://kicad-mcp-pro.oaslananka.dev/support`, `info@oaslananka.dev` |
| Price | Nothing is sold through the connector. Cloud may offer paid plans on its own website; listing texts and tool answers do not mention them. |
| Icon | `apps/cloud/assets/icon-512.png` |

Long description:

> KiCad MCP Pro lets Claude look at the KiCad projects you choose. Ask it to
> run the electrical and board rule checks, explain the results, trace a net,
> list the parts on a board or find a symbol in your libraries. If you allow
> editing, it can also change values, add labels and update the board from the
> schematic. KiCad and your design files stay on your own computer. A small app
> connects that computer to Cloud. You choose which projects each AI app can
> read or edit, and you can undo its edits on your computer.

What people need: KiCad 10, a computer that is switched on, and the KiCad MCP
Pro app running on it.

## Example prompts

1. "List my KiCad projects and check the schematic for electrical errors."
2. "Run the board rule check and explain each problem in plain words."
3. "Which parts are connected to the GND net in my schematic?"
4. "Summarize my board: size, layers, number of parts and tracks."
5. "Find a 555 timer in my symbol libraries and show its description."
6. "Change resistor R1 to 22K and update the board to match."

## Tools

The published names, titles, input schemas and hints come from
`scripts/build_cloud_direct_tools.py`. Every tool has a title and declares
`readOnlyHint` and `destructiveHint`. There is no catch-all tool while the
named tools are on. The set is 29 read tools, 15 write tools and
`list_projects`.

## Test cases

Use the review account, its paired computer and a copy of the public demo
project. Never use a private board.

| Ask | Expected tool | Expected result |
| --- | --- | --- |
| List my KiCad projects. | `list_projects` | Only the demo project, without a local path |
| Check the schematic for electrical errors. | `run_erc` | Number of violations with a list |
| Run the board rule check. | `run_drc` | Number of violations with a list |
| What is connected to GND? | `sch_trace_net` | Pins on the net |
| Find a 555 timer symbol. | `lib_search_symbols` | Library names and descriptions |
| Change resistor R1 to 22K and update the board. | `sch_modify_property`, `pcb_sync_from_schematic` | Only the value of R1 changes in both files |
| The same request with access set to **Read**. | `sch_modify_property` | `project_edit_permission_required`, and no file changes |
| Open a project I did not allow. | any, with another project ID | `project_not_granted` |
| Order this board from a manufacturer. | none | The connector has no such tool |
| Read the schematic while the computer is off. | any read tool | A clear message that the computer is not connected |

## Before submitting

- [ ] The release with the named tools and faster symbol search is live, and
      the demo computer runs that version.
- [ ] `CLOUD_MCP_DIRECT_TOOL_PILOT=true` in production, and `tools/list` in
      Claude shows the named tools.
- [ ] The privacy, terms and support pages open without signing in.
- [ ] `OPEN_SIGN_UP=true` in production, so that the reviewer and new users from
      the directory can sign in. Without it only `OWNER_ALLOWED_EMAILS` can.
- [ ] A new account can edit only a project on its own paired computer, and only
      after choosing **Edit** for the app.
- [ ] Every published tool was called once from Claude against the demo
      project. The portal asks for this confirmation.
- [ ] Removing the project permission and disconnecting the app both stop
      access at once.
