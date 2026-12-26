---
name: kicad-projects
description: Check, explain and, when the user allows it, edit the user's KiCad projects through the hosted KiCad MCP Pro connector. Covers electrical and board rule checks, net tracing, part lists, library search and small schematic and board changes.
---

# KiCad projects

Use this skill when the user wants a KiCad project checked, explained or
changed through the hosted KiCad MCP Pro connector.

## Access

- Use the remote `kicad-cloud` server, not a local stdio server.
- Use the platform's normal sign-in. Never ask for credentials, tokens or
  local paths, or try to reach a project the user did not allow.
- The user chooses Off, Read or Edit for each project on the Projects page.
  If a tool reports that a project is not allowed, is paused or is Read only,
  say so, point to that page and stop. Do not look for another way in.
- If the computer is offline or its app is too old, say so and stop.

## Find the project

1. Call `list_projects`. An empty list means that no project is allowed for
   this AI app yet.
2. If there are several projects, ask which one. Pass its `project_id`.

## Check and explain

- Overall state: `project_quality_gate`, `project_get_next_action`
- Checks: `run_erc` for the schematic, `run_drc` for the board
- Schematic: `sch_get_symbols`, `sch_trace_net`, `sch_get_connectivity_graph`
- Board: `pcb_get_board_summary`, `pcb_get_footprints`, `pcb_get_nets`
- Libraries: `lib_search_symbols`, `lib_search_footprints`

The checks run KiCad on the user's computer and can take up to a minute. Run
one at a time.

## Edit

Edit only when the user asked for that change.

1. Read the current state first, for example with `sch_get_symbols`.
2. Make the smallest change: `sch_modify_property` for a value,
   `sch_add_label` for a net name, `sch_add_symbol` for a new part.
3. If the board must match, run `pcb_sync_from_schematic`.
4. Read the changed item again, then run `run_erc` or `run_drc`.
5. Say what changed. If the project is open in KiCad, tell the user to reload
   it there before they save, or their old copy replaces the change.

Ask before you delete something. If an edit is refused, report the reason and
do not repeat it in another form.

## Report

Say which project was used, what was checked or changed, what was found and
what could not be checked. Explain each problem in plain words with the part or
net it concerns. A clean check is not approval to manufacture: never infer a
finished or production-ready board from it.

The connector enforces sign-in and project permissions itself; this skill only
gives instructions.
