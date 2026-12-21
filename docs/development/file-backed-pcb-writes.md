# File-backed PCB writes (design note, prototype)

Status: first operation (board outline) shipped as the `pcb_set_board_outline_file` tool (write mode, headless).

## Why

PCB mutation tools reach KiCad only through the IPC API, so they need a reachable KiCad. IPC edits live in the
editor's memory until KiCad saves, so file watchers (for example an editor extension) see nothing until then.
Schematic tools already write validated S-expression files. This note adds the same kind of path for the board,
for a deliberately small set of operations, as a bridge until headless IPC (`compatibility.yaml`, KiCad 11 preview).

Out of scope by policy: SWIG `pcbnew` (forbidden, `test_swig_guard.py`) and ad-hoc whole-file rewriting.

## Contract of a file-backed write

1. **Narrow.** One operation per adapter function. The first one sets the board outline (rectangle, optional corner
   radius). Tracks and vias follow only after this pattern proves out.
2. **Version gated.** The board's `(version N)` stamp must be in `OUTLINE_WRITE_VERSIONS`, a set of versions where the
   emitted syntax was verified against a real `kicad-cli`. Anything else is refused; older boards are upgraded first
   with `kicad-cli pcb upgrade` by the caller, never silently by the writer.
3. **Surgical.** Only top-level `Edge.Cuts` graphics are removed or added. Every other byte of the file, including line
   endings, is preserved. Footprint-internal `Edge.Cuts` shapes are untouched.
4. **Explicit intent.** Replacing an existing outline requires `replace=True`.
5. **Verified before publish.** The candidate is parsed by `kicad-cli pcb drc` in a temporary directory; a non-zero exit
   or an `invalid_outline` violation rejects it and the real file is never touched.
6. **Safe publish.** Path is confined under the allowed root, extension `.kicad_pcb`, no symlinks. A backup is copied
   to `.kicad-mcp-backups/`. The file is replaced atomically with `replace_if_unchanged`, so a concurrent edit makes the
   write fail instead of being overwritten.
7. **Typed errors.** Failures raise `KiCadMcpError` subclasses. The server currently classifies agent-visible error
   codes from the message text, so clients see `TOOL_EXECUTION_FAILED` with the specific message and hint.
8. **Open board.** Like the other file-based board tools, it refuses while the board is open in KiCad unless
   `allow_open_board=True`, in which case KiCad is asked to reload the file.

## Known limits

- Only KiCad 10 format `20260206` is verified. Add versions only with CI evidence for that version.
- Outline only. Tracks and vias are separate changes.
- The tool is in the `pcb_write` category and every profile that already exposes `pcb_set_board_outline`; it needs
  no live KiCad, so it is listed headless (unlike the IPC-only PCB mutation tools).
