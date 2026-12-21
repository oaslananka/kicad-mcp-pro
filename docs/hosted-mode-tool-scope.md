# Hosted (no-KiCad-GUI) mode: tool scope survey

Status: exploratory notes, not a policy document. Generated 2026-12-21 from
`docs/tools-reference.generated.md` (398 tools) plus a static call-graph scan of
`src/kicad_mcp`. The static classes below are inference. The "Measured" section
at the end records a smoke test against a real server started with no KiCad GUI
(`kicad-cli` 10.0.9 present, no IPC), and supersedes the inference where they differ.

## Method and limits

1. Declared metadata: the `Headless` and `Requires KiCad Running` columns of
   the generated reference. Both default to `no`, so `no/no` means *undeclared*,
   not "needs the GUI".
2. Static reachability: an AST scan that follows function names from each tool
   to `get_board()`, `get_kicad()`, `KiCad(` and `kipy`. It matches by function
   name only, so generic names cause false positives (for example the 14 `fp_*`
   and `jobset_*` tools "reaching" `execute_verified_signed_pcb_move`).
3. Manual spot checks of the representative paths listed under Evidence.

## Result

| Class | Tools | Meaning for a hosted mode |
|---|---:|---|
| A. Declared headless, no IPC reachable | 200 | Should work as is, given `kicad-cli` and a project folder on the worker. Exports, library, project, DRC/ERC rule files, manufacturing, variants, VCS, schematic reads. |
| B. Declared headless, IPC only reachable on a fallback path | 81 | Probably works. IPC is an optional enhancement or a best-effort reload. Needs a runtime test with no KiCad running; some hits are name-collision false positives. |
| C. Undeclared, file-based | ~59 | `sch_*` read and write tools (39), plus pure calculators (`si_*`, `pdn_*`, `thermal_*`, `check_power_integrity`, `kicad_*` discovery). Probably works; declare the metadata. |
| D. Undeclared, live-IPC mutation | ~13 | `pcb_add_text/segment/circle/rectangle/via variants/tracks_bulk`, `pcb_set_board_outline`, `pcb_refill_zones`, `pcb_save`, and similar. Use `execute_live_board_mutation`. Do not work without a running editor. |
| E. Declared `Requires KiCad Running` | 42 | Live PCB editing core: tracks, vias, zones, footprint move/place, edit groups and commits, routing planners/appliers, EMC checks. Not available without a live editor. |

Class totals: 200 + 81 + 75 undeclared + 42 = 398. Classes C and D split the 75
undeclared tools; the C/D counts are approximate (C+D ≈ 72 plus 3 unresolved:
`pcb_get_live_edit_state`, `pcb_highlight_net`, `pcb_set_net_class`).

## Evidence

- `pcb/basic_inspection.py` and `pcb/board_inspection.py`: live read with an
  `except self.access_errors` branch that returns file-backed results
  (`file_backed_nets`, `file_backed_board_summary`). PCB reads degrade to files.
- `tools/dfm.py::_try_get_board`: returns `None` when IPC is unavailable; DFM
  continues with `None` metrics.
- `tools/pcb.py::_board_is_open`: probe only; failure returns `False`.
- `tools/schematic.py`: the only `get_kicad()` call is `_reload_schematic_via_ipc`,
  which returns a "reload manually" message when KiCad is not connected.
  Schematic edits are therefore file-based; IPC is a best-effort GUI reload.
- `tools/pcb.py::pcb_add_text`, `pcb_set_board_outline`: build kipy items and
  call `execute_live_board_mutation`. No file-based write path exists. These
  tools lack the `@requires_kicad_running` decorator, so the catalog
  under-reports their dependency.

## Findings that matter for a hosted design

1. **PCB mutation has no headless path.** Reads fall back to files; writes do
   not. `src/kicad_mcp/tools/AGENTS.md` also forbids ad-hoc direct rewriting of
   `.kicad_pcb`. A hosted PCB editor therefore needs either a browser-side
   editor (PCB Jam / ZiroEDA class) that the MCP drives, or a new,
   policy-approved file-based write service. This is the main product gap.
2. **Schematic authoring is already mostly hosted-ready.** About 80 `sch_*`
   tools are file-based; only the GUI reload is IPC.
3. **Metadata drift.** Several live-IPC tools are undeclared (`pcb_add_*`,
   `pcb_set_board_outline`, `pcb_refill_zones`). Fixing the declarations makes
   the catalog usable as a hosted-mode capability filter. Tool metadata is
   executable policy here, so change it deliberately, with the generated-reference
   and tool-contract checks.
4. **Multi-tenancy.** Workers must not inherit ambient credentials (fixed for
   IPC in #2232). A hosted mode also needs per-user path isolation, resource
   limits and timeouts around `kicad-cli`.

## Suggested next steps

1. Run a headless smoke test: start the server with no KiCad and call one
   representative tool per class A/B/C to turn inference into evidence.
2. Correct the metadata for class D, then regenerate the reference.
3. Decide how PCB writes work in hosted mode before building the viewer UI.

## Measured: server started with no KiCad GUI

Setup: `kicad_mcp.server` over stdio, `KICAD_*` variables removed, temp project
from `kicad_create_new_project`, profile `full`, mode `write`. IPC probe:
connection refused.

**tools/list hides IPC tools by itself.** `server._filter_ipc_runtime_tools`
drops every tool whose capability record is `RuntimeRequirement.KICAD_IPC` when
no editor is reachable. Of 394 `full`-profile tools, 124 were hidden and 270 listed;
the server listed 274 in total because 4 listed tools are not in the `full` column.

| Why hidden | Tools | Notes |
|---|---:|---|
| Needs KiCad IPC | 68 | `pcb_add_*`, `pcb_set_*`, `pcb_save`, edit groups/commits, `pcb_delete_*`, `route_plan_*`/`route_apply_*`, `emc_*`. Matches class D+E. This is the real hosted-mode gap. |
| Operating-mode gate, not IPC | 56 | `export_gerber/drill/gencad/ipc2581/odb`, `export_manufacturing_package`, `mfg_*`, `jobset_*`, `fp_*`, `sym_*`. Listed only in `manufacturing` mode (164 tools exposed there; 35 of the 124 hidden tools appear). |

**Calls that succeeded with no KiCad running:** `kicad_create_new_project`,
`kicad_set_project`, `kicad_get_version` (reports `IPC connection: unavailable`),
`lib_list_libraries` (223 libs), `drc_list_rules`, `erc_list_rules`,
`variant_list`, `export_bom`, `run_erc`, `run_drc`, `dfm_run_manufacturer_check`,
`project_quality_gate`, `sim_validate_spice_setup`, `kicad_get_server_info`,
`pcb_get_board_summary`, `pcb_get_nets`, `pcb_get_footprints`,
`pcb_get_board_as_string`, `pcb_get_net_statistics`, `pcb_get_design_rules`,
`pcb_get_stackup` (the PCB reads report "file-backed fallback"),
`sch_list_sheets`, `sch_get_symbols`, `sch_add_wire`, `sch_add_label`,
`sch_get_wires`, `sch_trace_net`, `sch_get_net_names`, `sch_annotate`
(writes report "reload it manually in KiCad if needed"),
`si_calculate_trace_impedance`, `si_get_solver_capabilities`,
`si_list_dielectric_materials`, `pdn_calculate_voltage_drop`.

**Calls that failed or need follow-up:**
- `thermal_calculate_via_count` and `thermal_check_copper_pour` failed with
  "IPC connection dropped". They were classed as pure calculators in class C;
  they read the live board. Reclassify to class D-read.
- `vcs_list_checkpoints`: "No Git repository" (needs `vcs_init_git` first;
  expected, not an IPC issue).
- `check_power_integrity` and `si_calculate_trace_impedance` (first try) failed
  on missing arguments only.

**Corrections to the static classes:** class A and the file-backed parts of B
and C held up. Class C is optimistic for the `thermal_*` pair above. The
call-graph hits for `fp_*`/`jobset_*` were false positives, as suspected, but
those tools are still absent from `tools/list` in `write` mode because of the
operating-mode gate, not because of IPC.

## Not measured

- Tools gated to `manufacturing` mode were only counted, not called.
- No multi-user, concurrency, or resource measurements.
- The hosted PCB-write question (finding 1) is untouched by this test.

