---
name: cloud-project-review
description: Review the KiCad projects a user has allowed through the hosted KiCad MCP Pro connector, without editing. Runs electrical and board rule checks, traces nets, and summarizes schematics, boards and libraries.
---

# KiCad Cloud Project Review

Use this skill when the user wants a KiCad project checked or explained
through the hosted KiCad MCP Pro connector.

## Access boundary

- Use the remote kicad-cloud MCP server, not the local stdio server.
- Use the platform's normal sign-in. Never ask for credentials, tokens or
  local paths, or try to reach a project the user did not allow.
- This skill reviews only. Call the read tools below and never a tool that
  edits, even if the connector lists one. If the user asks for a change,
  describe it and let them decide outside this review.
- If a tool reports that the computer is offline, that the project is not
  allowed or that the local app is too old, say so and stop.

## Workflow

1. Call `list_projects`. An empty list means the user has not allowed a
   project for this AI app yet; point them to the Projects page.
2. If there are several projects, ask which one. Pass its `project_id`.
3. Pick the tools that answer the question:
   - Overall state: `project_quality_gate`, `project_get_next_action`
   - Checks: `run_erc` for the schematic, `run_drc` for the board
   - Schematic: `sch_get_symbols`, `sch_trace_net`, `sch_get_connectivity_graph`
   - Board: `pcb_get_board_summary`, `pcb_get_footprints`, `pcb_get_nets`
   - Libraries: `lib_search_symbols`, `lib_search_footprints`
4. The checks run KiCad on the user's computer and can take up to a minute.
   Run one at a time.

## Reporting

Say which project was reviewed, what was checked, what was found and what
could not be checked. Explain each problem in plain words with the part or net
it concerns. A clean check is not approval to manufacture: never infer a
finished or production-ready board from it.

The connector enforces sign-in and project permissions itself; this skill only
gives instructions.
