# File-backed PCB writes (design note, prototype)

Status: two operations shipped as write-mode, headless tools: the board outline (`pcb_set_board_outline_file`) and
tracks/vias (`pcb_add_copper_file`).

## Why

PCB mutation tools reach KiCad only through the IPC API, so they need a reachable KiCad. IPC edits live in the
editor's memory until KiCad saves, so file watchers (for example an editor extension) see nothing until then.
Schematic tools already write validated S-expression files. This note adds the same kind of path for the board,
for a deliberately small set of operations, as a bridge until headless IPC (`compatibility.yaml`, KiCad 11 preview).

Out of scope by policy: SWIG `pcbnew` (forbidden, `test_swig_guard.py`) and ad-hoc whole-file rewriting.

## Contract of a file-backed write

1. **Narrow.** One operation per adapter function. The first sets the board outline (rectangle, optional corner
   radius); the second adds explicit straight tracks and through vias. Neither plans routes.
2. **Version gated.** The board's `(version N)` stamp must be in `OUTLINE_WRITE_VERSIONS` / `COPPER_WRITE_VERSIONS`, sets of versions where the
   emitted syntax was verified against a real `kicad-cli`. Anything else is refused; older boards are upgraded first
   with `kicad-cli pcb upgrade` by the caller, never silently by the writer.
3. **Surgical.** Only top-level `Edge.Cuts` graphics are removed or added. Every other byte of the file, including line
   endings, is preserved. Footprint-internal `Edge.Cuts` shapes are untouched.
4. **Explicit intent.** Replacing an existing outline requires `replace=True`.
5. **Verified before publish.** The candidate is parsed by `kicad-cli pcb drc` in a temporary directory; a non-zero exit
   or an `invalid_outline` violation rejects it and the real file is never touched.
6. **Safe publish.** Path is confined under the allowed root, extension `.kicad_pcb`, no symlinks. A backup is copied
   to `.kicad-mcp-backups/`, which is refused when it is a link. The file is replaced
   atomically with `replace_if_unchanged`, so a concurrent edit makes the write fail instead of being overwritten.
7. **Typed errors.** Failures raise `KiCadMcpError` subclasses. The server currently classifies agent-visible error
   codes from the message text, so clients see `TOOL_EXECUTION_FAILED` with the specific message and hint.
8. **Open board.** Like the other file-based board tools, it refuses while the board is open in KiCad unless
   `allow_open_board=True`, in which case KiCad is asked to reload the file. "Open" means IPC reports a board, or
   pcbnew's lock file `~<board>.kicad_pcb.lck` sits next to it, which covers an editor running without the IPC API.
   A lock left over from a crashed KiCad can be deleted or overridden with `allow_open_board=True`.

## Which board writers work without a live editor

A tool declared `@headless_compatible` edits saved project files or only computes a plan, so it is listed without
KiCad running. That covers footprint sync and placement (`pcb_sync_from_schematic`, `pcb_auto_place_by_schematic`,
`pcb_align_footprints`, `pcb_place_footprints_file`, `pcb_group_by_function`, `pcb_place_decoupling_caps`, `pcb_block_place`), board features
(`pcb_add_mounting_holes`, `pcb_add_fiducial_marks`, `pcb_add_barcode`, `pcb_add_bitmap_board_art`,
`add_footprint_inner_layer_graphic`), stackup and design rules (`pcb_set_stackup`, `pcb_set_design_rules`), and the
outline and copper writers below. `tests/unit/test_pcb_runtime_discovery.py` fails when a tool's declaration and its
runtime classification drift apart. Only the outline and copper writers follow the full verify-then-publish contract
above; the older writers validate the board text and publish atomically, without a `kicad-cli` check or a backup.

## Tracks and vias (`pcb_add_copper_file`)

- **Appends only.** New `(segment ...)` and `(via ...)` items are inserted before the root's closing paren. Existing
  copper and every other byte are untouched, including line endings.
- **Nets by name.** KiCad 10 stores `(net "NAME")` with no numeric net table (confirmed by upgrading a KiCad 8 board
  with `kicad-cli`). A net the board does not already contain is refused, never invented. An empty net name writes
  copper with no net.
- **Copper layers only**, taken from the board's own layer table; `F_Cu` and `F.Cu` spellings are both accepted.
  Vias are through vias (`F.Cu` to `B.Cu`); blind and buried vias are out of scope.
- **Idempotent.** Item UUIDs derive from net, layer and geometry, so repeating a request skips what is already there.
  A request that adds nothing writes nothing and makes no backup.
- **Verified by KiCad, not by us.** The candidate must pass `kicad-cli pcb drc` (it loads) and survive
  `kicad-cli pcb upgrade --force` on a scratch copy with every new UUID still present, so KiCad itself kept each item.
- **No DRC gate.** The tool places the copper you ask for. DRC violations are reported in the result as information;
  run `run_drc` and the quality gates to judge them. It is not an autorouter and makes no manufacturing claim.

## Known limits

- Only KiCad 10 format `20260206` is verified. Add versions only with CI evidence for that version.
- Zones and arcs are not file-backed; they still use IPC.
- Both tools are in the `pcb_write` category; they need no live KiCad, so they are listed headless (unlike the
  IPC-only PCB mutation tools).
