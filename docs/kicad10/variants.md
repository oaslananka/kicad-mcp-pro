# KiCad 10 Variants

The `variant_*` tools build effective BOM variants from the active schematic and, on KiCad 10 style projects, store their state in the active `.kicad_pro` under the `variants` section.

## Tools

- `variant_list()` lists the known variants plus the default and active selections.
- `variant_create(name, base_variant=None)` creates a new variant or clones an existing one.
- `variant_set_active(name)` switches the active variant.
- `variant_set_component_override(...)` writes per-component enabled/value/footprint overrides.
- `variant_diff_bom(a, b)` returns a JSON BOM diff between two variants.
- `variant_export_bom(variant, format="csv")` writes a variant-specific BOM under `output/variants/`.
- Active variants are forwarded to compatible `kicad-cli` export commands through `--variant`.
- `export_manufacturing_package(variant="name")` exports a gated manufacturing package for a
  specific variant without changing the active variant saved in the project.

## Notes

When no valid `.kicad_pro` file is available, the tools fall back to the historical `.kicad-mcp/variants.json` sidecar so older or fixture-style environments still work safely.

## Native KiCad DNP overrides (opt-in)

By default `variant_set_component_override(...)` stores MCP project metadata. Native `kicad-cli --variant` exports do not read it, and the manufacturing handoff refuses it.

Pass `native_kicad=True` to write the population flag where KiCad itself reads it: a named `(variant (name "...") (dnp yes|no))` on the one saved instance path of the reference (`enabled=False` means DNP). Only this flag is qualified:

- Values and footprints are refused in this mode, and so are the variant name `default`, unknown references, multi-unit references, and duplicate or unsupported existing variant records.
- Nothing is migrated: existing MCP metadata overrides stay as they are, and only the schematic file that holds the symbol changes, through the normal atomic schematic write.
- Run `pcb_sync_from_schematic` afterwards to transport the override to the board footprint. Existing linked, single-unit hierarchical footprints are supported; other layouts are refused rather than guessed.
- Writing `enabled=True` stores an explicit `(dnp no)` for that variant, which is how a part stays populated in a variant while it is DNP by default.

MCP metadata previews (`variant_list`, `variant_diff_bom`, `variant_get_component_status`,
`variant_export_bom`) are not native variant BOM verification. They do not model
native instance overrides; inspect native KiCad exports for actual population.
For bounded saved-schematic DNP readback, opt in with
`variant_get_component_status(variant, reference, native_kicad=True)`. It reuses
the native linked-hierarchy identity evidence, requires a verified single-unit
instance and a saved named override in the hierarchy (or the default baseline),
and refuses selected MCP metadata overrides, ambiguous names or unsupported
native overrides. The response reports only schematic population, not PCB
population, BOM exclusion, alternate packages or manufacturing readiness.
Flat schematics and multi-unit target instances are not qualified by this path.
Unknown native names are refused instead of accepting CLI default fallback.
The legacy `variant_export_manufacturing_package` path refuses non-default
variants and any MCP metadata overrides instead of combining an unverified
metadata BOM with native fabrication outputs. Use the canonical gated
`export_manufacturing_package(variant="name")` path for native assembly outputs.
Case-insensitive aliases in MCP metadata are refused for native authoring and
manufacturing selection; no names are migrated automatically.
