# Agent-friendly tool workflow index

Use this page when an agent needs to choose tools by workflow instead of scanning an alphabetical reference.

## Recommended agent loop

```text
inspect -> plan -> modify -> preview -> ERC -> DRC -> DFM -> export -> summarize
```

Start read-only. Move to write tools only after the agent has explained the plan and the operator has approved the intended edits.

## Bind the active project first

Every workflow operates on one active project per server process. Bind it before other calls:

1. `kicad_set_project(project_dir, pcb_file, sch_file, output_dir)` — set the active KiCad project directory and its file paths.
2. `kicad_get_project_info()` — confirm the resolved paths (`kicad_set_project` returns the binding, but re-read it to verify).
3. `project_get_next_action()` — read the next high-priority action derived from the current project gate and follow it before improvising.

Project selection is process-wide, not per MCP session. A shared Streamable HTTP server pins the project at the first tool call and rejects `kicad_set_project` and `kicad_create_new_project` afterwards, so bind the project before connecting HTTP clients or run a dedicated `stdio` process per project. See [Configuration](configuration.md) for the HTTP binding rules.

## Workflow groups

| Workflow | Start with | Write or gated tools | Evidence to collect |
| --- | --- | --- | --- |
| Project discovery | `kicad_get_version()`, `kicad_set_project()`, `kicad_list_tool_categories()` | none | project info resource, tool category list, diagnostics |
| Schematic read | schematic hierarchy and inspection tools | none | sheet list, symbol/net summaries, ERC-relevant notes |
| Schematic write | read-only schematic inspection first | `sch_*` mutation tools, transactional writers | changed files, preview image, visual QA, ERC output |
| PCB read | board stats and board inspection tools | none | layer count, placement summary, DRC-relevant notes |
| PCB write | placement/routing plan first | placement, track, via, zone, and sync tools | changed files, DRC output, placement score, screenshots/renders |
| ERC/DRC | `schematic_connectivity_gate()`, DRC tools | none unless auto-fix is explicitly approved | rule output, warnings, blocking failures |
| DFM/manufacturing | `manufacturing_quality_gate()` | `export_manufacturing_package()` after gates pass | package path, manifest, gate summary |
| Preview/render | `sch_live_preview()`, render and visual diff tools | GUI-facing refresh only with explicit operator intent | PNG/SVG paths, manifest, visual diff, warnings |
| Sourcing/BOM | BOM and pricing tools | none unless fields are explicitly updated | unresolved line list, exact part-code matches, warnings |
| Diagnostics | `doctor`, capability and environment checks | none | runtime diagnostics, missing dependency list |

## Consistent project quality evidence

`project_quality_gate`, `project_quality_gate_report`, and
`project_professional_release_gate` reuse schematic parses only for one checked
saved-project evaluation. Native ERC and DRC still run normally. The bundle
returns `BLOCKED` and asks for a retry if the selected project, saved schematic
hierarchy, PCB, project file or local DRC rules change while checks run. Save
edits and rerun the entire gate rather than mixing results from different
revisions. This detects observed saved-file changes; it does not lock the
filesystem, freeze external libraries or certify unsaved editor state.

## Safe starter tools

For first contact, agents should prefer read-only discovery and diagnostics:

1. detect project and runtime version;
2. list available tool categories;
3. inspect schematic and board metadata;
4. run read-only gates and diagnostics;
5. render preview evidence where available;
6. summarize without changing files.

## Write-tool expectations

Before using write tools, the agent should state:

- which file or object will change;
- why the change is needed;
- which verification tools will run afterwards;
- what rollback or review evidence will be available.

After using write tools, the agent should collect structured output, changed files, visual evidence, and ERC/DRC/DFM results before making further changes.

### Default new-schematic authoring

For new functional schematics, follow the [wired-subcircuit-design skill](https://github.com/oaslananka/kicad-mcp-pro/blob/main/skills/wired-subcircuit-design/SKILL.md) before placement. Draw short connected power, reset/boot, decoupling and interface blocks with explicit orthogonal wires, use matched labels between distant blocks, and select the page from content extents. Keep component values distinct from net names. The existing automatic label-only layout is a collision-safe fallback, not a readability acceptance result. Review the native render, ERC, and expected pin-to-net membership separately (including component polarity); for cosmetic transformations preserve netlist/connectivity and reference identity, and refuse or roll back unsafe edits. Do not claim visual quality when native rendering is unavailable.

### PCB transaction scoping

`pcb_begin_commit`, `pcb_push_commit`, and `pcb_drop_commit` group live-board mutations into one native-live transaction in a persistent local MCP session. Only reviewed operations participate in an active transaction; the router keeps a fixed allowlist and each participating operation must supply a postcondition verifier.

Use `pcb_get_live_edit_state` to inspect the transaction state without opening
a transaction. Its `transaction_support_status` is `unknown` until a native
begin attempt establishes evidence, `supported` after a successful begin,
or `unsupported` when native grouping is unavailable. Evidence expires when
the observed IPC connection epoch changes. The existing
`transaction_supported` boolean stays conservative for older clients: only
`supported` produces `true`; `false` alone does not distinguish unknown from
unsupported. Neither field authorizes mutation or overrides recovery guards.

`pcb_add_tracks_bulk` is **not** in that allowlist. While a transaction is open, calling it is refused with: *"pcb_add_tracks_bulk does not participate in the active native-live transaction. Commit or discard the transaction before using this operation."* Bulk track additions therefore cannot be staged inside a commit group. Either add tracks one at a time with `pcb_add_track` (which does participate), or commit or drop the current transaction before running the bulk call. On an IPC failure the session state becomes ambiguous and further transactions are blocked until the active board is reconciled, so treat a transaction as a single long-running unit rather than interleaving unrelated tool calls.

Before planning a footprint move, read the actual live position and rotation.
A standalone `pcb_move_footprint` (or its `pcb_move_component` alias) that
already matches the requested pose reports a verified no-change result without
resubmitting the footprint to KiCad. This avoids known native serialization
side effects even when the target pose is unchanged. Position comparison and
assignment use the same rounded integer nanometres. Do not include redundant
moves in an edit group: native reads can still expose the committed pose while
a change is staged, so a matching committed pose inside a transaction is
refused and the group is rolled back rather than claiming a successful edit.
Inspect the live state again before constructing a new group. The legacy
signed move contract requires an actual mutation and denies an already
satisfied pose rather than claiming a native commit. This does not resolve
native geometry serialization issues on genuinely changed poses.

**Cloud Tunnel:** a Connector worker is scoped to one request. Do not split a
transaction into separate begin, move and push calls. Discover
`pcb_apply_edit_group` through `local_mcp_catalog`, then send one
`local_mcp_write` with the complete group of 1–16 reviewed moves, tracks, vias,
item deletions. Footprint layer changes are excluded: KiCad 10.0.8 can regenerate
footprint property UUIDs during native rollback, so exact restoration cannot
be promised (see [#1954](https://github.com/oaslananka/kicad-mcp-pro/issues/1954)).
The separate footprint-side tool is unchanged. Use `disposition: "commit"` to
publish the verified group as one undo step, or `"drop"` to verify rollback.
The response distinguishes a verified commit, verified rollback, no start and
an unknown outcome. A committed group is not a disk save; verify the live PCB
and save separately when appropriate. If the group is not advertised, the
Connector does not support this workflow yet.

Normal edits use the existing project/app Edit grant. No extra approval is
needed for a group. If an outcome cannot be verified, stop issuing writes.
Inspect the PCB in KiCad and use its normal save/discard workflow before
closing and reopening that editor. Read `pcb_get_live_edit_state` through
the Connector again; recovery is only cleared when the same selected PCB is
verified in a new native editor instance on the same IPC endpoint. The
previous outcome remains unknown. Inspect the current board and plan a fresh
edit instead of replaying the lost request. Never automate discarding
unrelated unsaved work.

## Reviewed rail-width constraints

Do not derive physical constraints from a voltage/current budget or an
interface name alone. Import the design spec with explicit peak rail current,
bind the correct PCB, save any live edits, and avoid concurrent editing of
the board or custom rules. In write mode, call
`generate_board_constraints()` without arguments. The missing-input result
reports `extra.saved_board` (filename, SHA256, net names and copper layers)
without modifying files. Resolve any inspection error before continuing.

Obtain the actual copper thickness for each requested layer, a reviewed
temperature-rise limit and the manufacturer's minimum trace width. The
following is an illustrative input, **not** a recommended design:

```json
{
  "board_sha256": "<sha256 from extra.saved_board>",
  "reviewed_rails": [
    {
      "net_name": "+5V",
      "layer": "In1.Cu",
      "copper_thickness_mm": 0.035,
      "max_temp_rise_c": 10,
      "fabrication_min_width_mm": 0.15
    }
  ]
}
```

Use the exact saved net and native copper layer name. The first-order
IPC-2221 estimate is rounded upward and floored by the supplied fabrication
minimum. It is not an independent validation of copper thickness, thermal
capacity, voltage drop, vias, insulation, or manufacturing suitability. The
tool adds only the selected net/layer width rules to the selected PCB's
custom rule file in one atomic replacement. It refuses ambiguous names,
legacy generated rules and potentially overlapping existing width rules
rather than removing or replacing reviewed constraints. Identical requests
are no-ops. Review conflicting rules manually; do not delete them simply to
make generation succeed. The saved-board digest does not attest unsaved
editor state or eliminate races with external applications.

Inspect the result and custom rule precedence, run
`drc_check_rule_conflicts()` and `run_drc()`, and review the actual routed
current path. Use separately reviewed differential-pair width, spacing and
length requirements with `route_differential_pair`; impedance and timing
require stackup evidence. HV clearance and creepage require application-
specific qualified review. Neither this tool nor a clean DRC is sign-off.

## Optional repeated PCB verification

Use `pcb_quality_gate()` for ordinary saved-board verification. For critical
review or investigation of inconsistent DRC reports, explicitly request
`pcb_quality_gate(repeated=True)`. This runs three sequential native stored-board
DRC checks, within a shared 180-second CLI time budget (each CLI call also honors
the configured timeout), and retains the strict stored copper-zone check.
The default path and warning policy are unchanged.

The result includes the number of accepted runs, per-run native report paths
and hashes, a union report path/hash, finding counts, policy metadata, and
instability or incomplete-evidence reasons. Each invocation uses a fresh output
directory. The union retains the maximum observed multiplicity per native
finding identity; a union of capped lists is still incomplete evidence.
A changing, failed, or incomplete run cannot produce a passing gate.
Follow the reported next action and rerun with `repeated=True` after remediation.

The board, matching project/custom-rule files and local library table hashes
are sampled during the call. These are within-run fingerprints, not an
immutable snapshot of unsaved editor state, a historical approved rule baseline,
or proof of external library closure. Native KiCad may create local sidecar
files; the verification does not edit design inputs or authorize fabrication.
Known report limits are qualified only for the supported versions documented in
the native report-limit checker. Use the original reports for inspection;
do not equate observed union counts to exhaustive findings.

## Footprint keepout intent during stackup changes

KiCad can save a footprint rule area using only the currently enabled copper
layers, even when the original library declares every copper layer. A layer
count change must preserve known all-copper intent without expanding an
explicitly restricted rule. File-based library import records this intent in a
hidden footprint field (`KICAD_MCP_RULE_LAYER_INTENT`) scoped to rule UUIDs.
Cloning updates the recorded identities along with the copied rule areas.

If `pcb_set_stackup` reports ambiguous copper keepout intent, inspect the
footprint and original design intent before retrying. Use the exact
`footprint UUID/rule UUID` key in the diagnostic as a key in the optional
`keepout_layer_intents` mapping. Select `all_copper` only for an area intended to
protect every enabled copper layer; `fixed_layers` preserves its current
concrete layer mask. Do not infer an all-copper policy merely because a saved
rule covers every current layer. Unknown identities or conflicting/stale
provenance refuse the edit rather than silently widen a rule. For a missing
UUID, save and inspect the board in KiCad before resolving intent. Review
stale provenance against the actual rule areas before changing it. Ordinary
board-owned custom rule areas are not reinterpreted.

A successful stackup consistency gate is not RF protection or manufacturing
approval. Verify saved rule-area masks and native DRC and refill on every
relevant layer after changing the stackup.

## Project-relative libraries during a fresh refill

Zone-fill verification refills copper on a throwaway copy of the board, never on the
saved file. The scratch directory receives the board, its `.kicad_pro` and `.kicad_dru`
siblings, and copies of the project `fp-lib-table` and `sym-lib-table`. In those copies
every `${KIPRJMOD}` is replaced with the absolute path of the original project
directory, so project-relative footprint and symbol libraries stay reachable after the
board moves elsewhere.

A local library that is reachable only through a relative path outside those tables is
not resolvable in the scratch copy, and the resulting refill is not valid evidence about
the saved board. Register project-local libraries through the project library tables with
`${KIPRJMOD}` so the refill resolves them, and treat an unresolvable library as a
blocked comparison rather than a passing one. The probe reads the original project files
and never edits them; the refilled board exists only for the comparison.

Maintainers can reproduce the KiCad 10 native acceptance using
`tests/integration/test_native_footprint_rule_intent.py`. Set
`KICAD_NATIVE_KEEPOUT_CLI` to an installed KiCad CLI executable and
`KICAD_NATIVE_KEEPOUT_FOOTPRINT` to the stock `RF_Module:ESP32-C6-MINI-1`
footprint file, then run that test with the locked project environment. It
uses a disposable project and checks intentional inside/outside DRC probes
and filled polygons, not a production-ready DRC pass.

## Common failure states

- **Project not found:** ask for a valid folder containing a `.kicad_pro` file.
- **KiCad CLI unavailable:** continue with file-backed checks where possible and report missing runtime capability.
- **Preview unavailable:** return the renderer diagnostic and avoid claiming visual confirmation.
- **Gate failed:** stop export or downstream workflow until the failure is reviewed.
- **Readonly mode:** explain that write tools are intentionally unavailable for onboarding.

## Related references

- [Tools Reference](tools-reference.md)
- [Generated Tools Reference](tools-reference.generated.md)
- [Safe Live Preview](workflows/live-preview.md)
- [Manufacturing Export](workflows/manufacturing-export.md)
