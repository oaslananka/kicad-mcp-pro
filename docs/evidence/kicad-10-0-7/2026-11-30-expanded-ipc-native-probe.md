# Expanded IPC native probe — 2026-11-30

**Status: blocked.** Tracked in [#2013](https://github.com/oaslananka/kicad-mcp-pro/issues/2013). Stable `kicad-python 0.9.0` is available and the binding
availability gate passes. This observation does not extend the historical
[#1181](https://github.com/oaslananka/kicad-mcp-pro/issues/1181) acceptance
of existing 10.0.7 surfaces. No exact 10.0.7 editor or MCP tool qualification
is claimed here.

## Reproduction

On Windows, close other KiCad editors before running the opt-in probe using the
locked Python environment. Select the absolute installed local KiCad bin directory.

```powershell
uv run --locked --all-extras python -m scripts.kicad_expanded_ipc_native_probe --bin-dir 'C:\Program Files\KiCad\10.0\bin'
```

The probe verifies the versioned repository fixture's SHA-256, creates a fresh
private project/configuration/socket, validates the live board identity before
mutations, and reuses the existing GUI smoke launcher to stop only the editor it owns. The caller IPC token is isolated for the private connection. The original v1 probe emits JSON and returns 2 on
semantic mismatch; exit 0 requires all thirteen mandatory checks to be present and boolean true.
The current v2 probe additionally requires persisted deletion (fourteen checks). It is not a new
required PR gate, and never promotes product compatibility automatically.

## Native observation

- Repository fixture baseline: `99640abefcbd09c5c112ae413af7720ff785e199`.
- Native editor: KiCad 10.0.8; SDK: 0.9.0, exact locked wheel hashes verified.
- Fixture: `tests/fixtures/kicad-10-0-7-drill-marks/npth-stored-full-drill.kicad_pcb`;
  SHA-256 `efce7e87bda545a6a4e35c6fecebafca63c2a15c3f3fb7d31a56b261117a935c`.
- Exact executed probe: [revision a73e3120](https://github.com/oaslananka/kicad-mcp-pro/blob/a73e3120f533ee94942cc49db19a85a8c8843627/scripts/kicad_expanded_ipc_native_probe.py),
  SHA-256 `79f2ad2afb93997dd81922216dd0abb622dc1ec593f53a4715980793f6be7875`.
- Subsequent comparison and import refactor (SHA-256
  `2191a465b443e1ab0ddfec8b5d66c9e376fe6cc49f68dc09358cbd7c700dad32`):
  the shared predicate requires the requested state to equal both independent
  snapshots, the replacement filename is a constant, and the existing pytest
  token-isolation context uses the module-qualified import. Positive and negative
  unit cases cover this predicate, including changed UUIDs. The revised bytes
  have not been rerun on the Windows editor; the native results below refer to
  the executed revision above.

| Check | Result |
| --- | --- |
| Empty collections, create/read, transaction rollback | PASS |
| Reference-point update | FAIL: requested (16,16) mm; returned, re-read and reopened (15,15) mm, same UUID and size |
| Table update | FAIL: requested `SDK090 updated`; returned, re-read and reopened `SDK090`, same UUID |
| Embedded file add and replace (synthetic bytes) | PASS |
| Save and reopen observed values and embedded bytes | PASS |
| Save and reopen requested values | FAIL |
| Live delete/clear | PASS; persisted deletion not tested |
| Original fixture and default common configuration unchanged | PASS |

The exact probe returned 2 (`blocked`), ten checks true and three false. The
same failure was observed in earlier independent single-item update calls. No
exception was raised by those calls; the returned data itself exposed the mismatch.

## Linux follow-up — 2026-12-14 (probe v2)

The same opt-in probe now accepts an explicitly isolated Linux Xvfb session
with kicad-python 0.9.3. Windows retains the reviewed 0.9.0 and 0.9.3 binding
options; this v2 change is not new Windows native qualification. On Linux,
use a private disposable display, profile, temp directory and network/IPC/PID
namespace; `--linux-isolated` is the operator's opt-in, not an OS sandbox
creator or proof of isolation. Do not use an existing production editor.
For example, from the reviewed checkout with an already installed locked
Python environment (`VENV` is its absolute path), on a host with Bubblewrap,
Xvfb, an existing `$HOME/.cache`, and a local `/usr/bin/pcbnew`. Keep the
scratch directory outside `/tmp` because the sandbox mounts a private `/tmp`:

```bash
scratch=$(mktemp -d "$HOME/.cache/kcp-ipc-linux-v2.XXXXXX")
mkdir -p "$scratch/home/.config" "$scratch/cache" "$scratch/run"
chmod 700 "$scratch/run"
bwrap --unshare-net --unshare-ipc --unshare-pid --ro-bind / / \
  --bind "$scratch" "$scratch" --tmpfs /tmp --tmpfs /run/user \
  --proc /proc --dev /dev --die-with-parent --clearenv \
  --setenv HOME "$scratch/home" --setenv PATH "$VENV/bin:/usr/bin:/bin" \
  --setenv XDG_CONFIG_HOME "$scratch/home/.config" \
  --setenv XDG_CACHE_HOME "$scratch/cache" \
  --setenv XDG_RUNTIME_DIR "$scratch/run" --setenv LANG C.UTF-8 \
  --setenv PYTHONPATH "$PWD/src:$PWD" --setenv PYTHONDONTWRITEBYTECODE 1 \
  --chdir "$PWD" /usr/bin/xvfb-run -a -s '-screen 0 1280x900x24' \
  "$VENV/bin/python" -m scripts.kicad_expanded_ipc_native_probe \
  --bin-dir /usr/bin --linux-isolated > "$scratch/report.json"
```

Actual Ubuntu 26.04.1, KiCad 10.0.9, kicad-python 0.9.3 and MCP SDK 2.3.0
run against the unchanged owned fixture on base
`147b608452693e50e5dc2ea346b6d60001d4f3b7` with the v2 probe SHA-256
`db057dfc55f4b9b93d19aa020ccb259999d3554f6fde008fb9d2116b10de8941`.
[Original sanitized result](2026-12-14-expanded-ipc-native-linux.json), SHA-256
`35b15cbc3981a842ed3f56e4d225632f37679280bfe31a85da8b93ed7610fa3e`:
11/14 true, three false, exit 2, no execution exception. Reference and table
requested values still differ from returned, independently read and reopened
values with unchanged UUIDs; the new save-and-reopen deletion check passes.
The final saved board's SHA-256 equals the pristine fixture. Original fixture
and default common configuration are unchanged. The earlier Linux adapter
observation is retained in [#2013](https://github.com/oaslananka/kicad-mcp-pro/issues/2013).
No product mutation surface is promoted. The native update limitation remains.

## Source-supported explanation and acceptance boundary

The official [10.0.8 update handler](https://gitlab.com/kicad/code/kicad/-/blob/10.0.8/pcbnew/api/api_handler_pcb.cpp)
deserializes the incoming item, calls `CopyFrom` for ordinary board items, then
serializes the original item. Neither [PCB_POINT](https://gitlab.com/kicad/code/kicad/-/blob/10.0.8/pcbnew/pcb_point.h)
nor [PCB_TABLE](https://gitlab.com/kicad/code/kicad/-/blob/10.0.8/pcbnew/pcb_table.h)
(over its container base) overrides the [base implementation](https://gitlab.com/kicad/code/kicad/-/blob/10.0.8/pcbnew/board_item.cpp#L76),
which assigns the base object. This is consistent with the observed derived-field
update loss; no patched native binary was tested.

Keep the expanded MCP feature blocked until a supported native path passes update,
UUID, undo/rollback, negative cases and save/reopen acceptance on the claimed
versions and platforms. Do not substitute remove/recreate, returned item count,
or binding availability for that evidence. No production board changes, native
binary patch, upstream support submission or manufacturing acceptance occurred.
