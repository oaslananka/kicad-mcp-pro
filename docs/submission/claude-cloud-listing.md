# Claude directory listing for the hosted Cloud connector

These are the values for listing the hosted connector as a single remote MCP
server. The current status is only in
[`docs/public-listing.md`](../public-listing.md). The local stdio server has its own
page, [`anthropic-directory.md`](anthropic-directory.md).

Rules read on 2026-12-27:
[submission](https://claude.com/docs/connectors/building/submission),
[review criteria](https://claude.com/docs/connectors/building/review-criteria) and
the [directory policy](https://support.claude.com/en/articles/13145358-anthropic-software-directory-policy).
Read them again on the day of submission.

The owner submits at `https://claude.ai/directory/manage`: **Submit new**, then
**MCP connector**. The form reads the tools from the live server and saves the
progress only in that browser. After the automatic scan the listing becomes a
Community connector, and it appears in the directory once the owner chooses
**Publish**. Record the result only in
[`docs/public-listing.md`](../public-listing.md).

## Source

| Field | Value |
| --- | --- |
| Server | The custom connector `https://kicad-mcp-pro.oaslananka.dev/mcp` |
| URL configuration | Everyone uses the same URL |
| Authentication requirement | Always required |
| Authentication method | OAuth sign-in, Client ID Metadata Document |
| Additional headers | None |

## Listing

| Field | Value |
| --- | --- |
| Name | Unofficial KiCad MCP Pro by oaslananka |
| URL slug (cannot be changed later) | `oaslananka-kicad` |
| One-liner | Check and edit the KiCad schematics and boards on your own computer. You choose the projects and whether each may be edited. Unofficial and open source. |
| Categories | Development tools, Productivity, Education |
| Author | oaslananka, `https://github.com/oaslananka` |
| Documentation | `https://oaslananka.github.io/kicad-mcp-pro/cloud/getting-started/` |
| Privacy policy | `https://kicad-mcp-pro.oaslananka.dev/privacy` |
| Support | `https://kicad-mcp-pro.oaslananka.dev/support` |
| Icon | `https://kicad-mcp-pro.oaslananka.dev/assets/icon-512.png` |

Description:

> Ask Claude about a KiCad project on your own computer. Claude can run KiCad's
> electrical and design rule checks and explain each problem, trace a net, list
> the parts on a board and search your installed symbol and footprint libraries.
> If you allow editing, it can also change values, place symbols, add wires and
> labels and update the board from the schematic.
>
> KiCad and your files stay on your computer. A small companion app connects it
> to the service, and only what a request needs passes through. You need KiCad 10,
> a free Cloud account and a computer that is switched on with the KiCad MCP Pro
> app running.
>
> For each project you choose Off, Read or Edit. Your computer saves a backup
> before every edit, and you can undo it there.
>
> This is an unofficial, open-source integration by oaslananka. It is not
> affiliated with or endorsed by the KiCad project. Results do not certify
> electrical correctness or readiness for manufacturing.

## Use cases

- **Find and explain problems.** Run the rule checks and get each result in
  plain words with the part or net it concerns.
- **Understand a design.** List parts, nets, layers and tracks, or follow one net
  through all sheets.
- **Make small, reviewed changes.** Change a value, add a label or place a symbol,
  then update the board and run the checks again.

Example prompts, in the same order:

1. Run the electrical and board rule checks on my LED indicator project and explain each problem.
2. What is connected to GND in my LED indicator project, and which parts are on the board?
3. Change resistor R1 to 2.2k, update the board to match and run the checks again.

What people need before they connect: KiCad 10, a Google or GitHub account, and
the KiCad MCP Pro app on the computer that holds the project.
Reads or writes: both. Writing is off for a project until the user chooses Edit.

## Screenshots

The form had no field for pictures on 2026-12-27. They are ready in case a
reviewer asks for them. PNG, 1200 pixels wide, only the card. `node scripts/render-listing-screenshots.mjs`
in `apps/cloud` renders them again from the built card.

| File in `docs/assets/cloud-listing/` | Prompt |
| --- | --- |
| `projects.png` | List my KiCad projects. |
| `board-open.png` | Is the board of my LED indicator project open in KiCad? |
| `read-only.png` | Which of my KiCad projects can you edit? |

## Company, data and launch

| Question | Answer |
| --- | --- |
| Company | oaslananka, `https://github.com/oaslananka` |
| Contact | The owner's own address, entered in the portal |
| Whose API is it? | Our own service. It runs the open-source KiCad program that the user installed. |
| Personal health data | No |
| Sponsored content or advertising | No |
| Moves money or trades | No |
| Generates images, video or audio with AI | No |
| Collects conversation data | No. Cloud receives tool calls only and does not store their arguments or results. |
| Links opened by the card | None |

Additional notes for the reviewer: the server is our own service and passes each
call to the companion app on the user's computer. Tools need a computer that is
switched on and connected; without one they answer with a clear message.

The seven acknowledgments under **Compliance** are legal statements. The owner
reads and answers them personally.

Do not put credentials in the portal. If a Verified review follows and the
reviewer asks for test access by e-mail, use the
[review account](chatgpt-cloud-listing.md#review-account).

## Tools

The published names, titles, descriptions, input schemas and hints come from
`scripts/build_cloud_direct_tools.py`; the reviewed texts are in
`scripts/cloud_direct_tool_texts.json`. Every tool has a title, `readOnlyHint`
and `destructiveHint`. There is no catch-all tool while the named tools are on.
The set is 29 read tools, 15 write tools and `list_projects`.

## Test cases

Use a copy of [the LED indicator demo](https://github.com/oaslananka/kicad-mcp-pro/tree/main/examples/gallery/led-indicator),
never a private board.

| Ask | Expected tool | Expected result |
| --- | --- | --- |
| List my KiCad projects. | `list_projects` | Only the demo project, without a local path |
| Check the schematic for electrical errors. | `run_erc` | No violations |
| Run the board rule check. | `run_drc` | One warning: a silkscreen text on a solder pad |
| What is connected to GND? | `sch_trace_net` | J1, C1 and D1 |
| Find a 555 timer symbol. | `lib_search_symbols` | Library names and descriptions |
| Change resistor R1 to 2.2k and update the board. | `sch_modify_property`, `pcb_sync_from_schematic` | Only the value of R1 changes in both files |
| The same request with access set to **Read**. | `sch_modify_property` | `project_edit_permission_required`, and no file changes |
| Open a project I did not allow. | any, with another project ID | `project_not_granted` |
| Order this board from a manufacturer. | none | The connector has no such tool |
| Read the schematic while the computer is off. | any read tool | A clear message that the computer is not connected |

## Before submitting

- [ ] The release with the reviewed tool texts is live, and the test computer runs
      that version.
- [ ] `CLOUD_MCP_DIRECT_TOOL_PILOT=true` and `OPEN_SIGN_UP=true` in production, and
      Claude shows the named tools.
- [ ] The documentation, privacy, terms and support pages open without signing in.
- [ ] The form captured the tool texts of the release. Claude keeps the old list
      until the connector is disconnected and connected again under **Plugins**;
      then reload the form and choose the connector again under **Source**.
      **Content** shows no suggestion.
- [ ] **Source** still says **Client ID Metadata Document**. Choosing the connector
      again can reset it to Dynamic Client Registration.
- [ ] Optional: every published tool was called once from Claude or MCP Inspector.
      The portal has a separate box for this. On 2026-12-27 all 45 tools ran on
      staging with KiCad 10.0.9 through a scripted MCP client, which is not the
      same statement.
- [ ] Removing the project permission and disconnecting the app both stop access
      at once.
