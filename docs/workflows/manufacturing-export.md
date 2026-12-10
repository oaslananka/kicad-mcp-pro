# Manufacturing Export

This is the end-to-end path from a routed board to a gated, signed-off release
package — including sourcing, part validation, and the manufacturing sign-off.
Each step lists the tool to call and what a good result looks like.

## 1. Source real, sourceable parts

Search a live distributor catalog. `jlcsearch` needs no credentials; `nexar`,
`digikey`, and `mouser` use credentials supplied by a trusted process environment
(`NEXAR_CLIENT_ID`/`NEXAR_CLIENT_SECRET`, `DIGIKEY_CLIENT_ID`/`DIGIKEY_CLIENT_SECRET`,
`MOUSER_API_KEY`).

```text
lib_search_components(keyword="STM32F103C8T6", source="digikey", min_stock=1000)
```

Expected: one line per match with `MPN | package | stock | unit price | basic/extended`,
and — when the provider reports it — `lifecycle` and `RoHS`. Prefer in-stock,
lifecycle-`Active`, RoHS-compliant parts. If a credentialed source is unconfigured
the tool says so and you can fall back to `source="jlcsearch"`.

## 2. Check derating and approved-vendor compliance

Before committing a part, confirm it is operated within its derating limit and is
from an approved vendor.

```text
lib_check_derating(kind="capacitor", parameter="voltage",
                   rated_value=25.0, operating_value=12.0,
                   manufacturer="Murata", approved_vendors=["Murata", "TDK"])
```

Expected: `Part sourcing compliance: PASS` with a derating line (utilization vs the
limit) and an AVL line. A part over its derating limit or off the approved-vendor
list returns `FAIL`. Derating factors are conservative general practice, not a
named MIL/IPC mandate — the verdict says so.

## 3. Validate footprints against IPC-7351B

For chip passives, confirm the land pattern matches the IPC-7351B nominal (a hard
gate — gross deviation blocks).

```text
lib_validate_footprint_ipc7351(footprint_path="footprints/C_0805.kicad_mod",
                               size_code="0805", density="B")
```

Expected: `Footprint IPC-7351B validation: PASS`. `FAIL` lists the per-dimension
deviation (pad width/height/pitch vs nominal). Scope is chip passives (0201–2512)
against the IPC standard nominal, not a datasheet-specific land pattern.

## 4. When editing an existing board: scope the re-validation

After changing an existing project, do not re-run everything blindly. Assess which
gates the change can affect.

```text
project_assess_edit_impact()
```

Expected: an `Edit-impact analysis` listing each semantic change and `Gates to
re-run:` vs `Gates preserved:`. Re-run only the impacted gates; the preserved ones
stay proven.

## 5. Run the full quality gate

```text
project_quality_gate()
```

Expected: `PASS`. If not, stop and fix the reported blocking issues, then re-run.
`pcb_transfer_quality_gate()` confirms named schematic pad nets survived sync; run
`run_drc()` / `run_erc()` for detailed reports.

### JLCPCB two-layer PTH preflight (partial, read-only)

For an active two-copper-layer board and the bundled `JLCPCB/standard`
profile, run `dfm_run_manufacturer_check()` before sign-off. The conservative
source-board preflight measures the **nominal** ring of centered circular
through-hole pads with round drills. A 0.65-mm copper diameter and 0.40-mm
drill has a nominal ring of **0.125 mm** and is reported as a **FAIL** against
the published **0.180-mm** 2-layer/1-oz PTH process minimum. Noncircular or
custom pads and plated/oval drill slots are counted as **unmeasured**.

Even a board with no detected undersized simple pads retains an actionable
**WARN**, not fabrication approval. The tool does **not** verify actual copper
weight, finished hole dimensions, registration, plating, soldermask dams,
pad-to-pad spacing or vendor CAM capabilities. A missing saved PCB file also
retains a WARN. Collect written manufacturer acceptance and separately verify
these constraints before considering a production order. Do not widen USB-C
pads to fix ring clearance without rechecking adjacent-net spacing.

## 6. Produce the manufacturing sign-off

Bind every declared design-intent requirement to a passing check, with provenance.

```text
project_signoff_report()
```

Expected: `Manufacturing sign-off: PASS` with each requirement bound to its backing
gate(s), the checks, and provenance (engine versions, rule profile, intent and
content hashes). A board with **no declared intent** is `UNVERIFIED`, not a silent
PASS — declare requirements with `project_set_design_intent()` first.

## 7. Gated release

`export_manufacturing_package()` is the final step and is hard-gated on the same
project gate, so it runs only once the gate is clean **and** a project-local human
approval evidence JSON file is supplied via `approval_evidence_path`. That file must
include `approved_by`, `approved_at_utc`, `approval_scope`, and `approved_project_files`:
an array of project-relative `path` and lowercase hexadecimal `sha256` pairs,
sorted by path, covering all project schematic, PCB, project and design-rule
files, the project specification and the variant sidecar when present. The reviewer must approve those
exact bytes; any added, removed or modified file invalidates that approval.
Older unbound approvals must be replaced with a fresh review. The legacy
variant package tool also requires this evidence and the same project gate. The export writes a
`manufacturing_release_report.json` that links the approval evidence, quality-gate
outcomes, exported Gerber/drill/BOM/PnP/IPC artifacts, file sizes, and SHA256 hashes.
The report is published only after required exports succeed and produce nonempty
files, supported optional exports succeed, and the same approval evidence is
revalidated. Archive previous manufacturing outputs (Gerber/drill, BOM,
pick-and-place, IPC-2581, ODB++, and the previous release report) before starting
another package. Existing files are not overwritten by the package workflow.
If an export fails, no new release report is published; incomplete output may
remain for diagnosis and must be archived before retrying. If an interrupted
process leaves the `.manufacturing-package-in-progress` directory behind,
verify no export is running before removing that empty lock directory.
The report inventories only the expected manufacturing artifacts, not unrelated
files in the output directory. When the report exists, downstream manifest and release
evidence generation verify its exact relative artifact paths, sizes and SHA256
hashes rather than discovering unrelated files. An invalid report or active
package lock blocks these operations even if missing artifact coverage is waived.
An attempted gated export creates an incomplete-package marker before any
manufacturing artifacts are written. Until the verified report is published
and the marker is removed, downstream release evidence and manifest tools
refuse the directory (even with a coverage waiver). Archive the entire
incomplete output directory before retrying; do not remove only the marker.
The gated assembly CSV uses millimetres, excludes native DNP components, retains
supported supplier field names, and verifies that the BOM and placement
reference sets match. Intentional BOM-only or placement-only exclusions must
be resolved before this handoff. MCP-authored variant overrides that have not
been verified by native KiCad are blocked rather than silently ignored.
Standalone debug CSV/ASCII placement output retains its legacy inch values
and does not exclude DNP components.
Standalone release tools without a handoff report retain their file-discovery
behavior; file discovery alone does not establish human-approved provenance. File presence and hashes do not replace the
fabricator's format and layer-completeness checks.
Direct `export_*()` tools do not enforce the full gate or approval evidence — use
them only for low-level debug or interchange artifacts, switching to a broader
profile (`full`/`minimal`) if needed. Finish with `mfg_generate_release_manifest()`
for the SHA256-signed, provenance-stamped manifest.
