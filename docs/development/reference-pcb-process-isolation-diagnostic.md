# Diagnostic: Linux process identity of an isolated PCB IPC server

This **read-only diagnostic** supports #1214's pending real KiCad GUI/PCB-phase isolation prerequisite. It intentionally **does not unlock** the reviewed PCB `reference_ops_server` phase, execute an agent, modify a PCB, reserve an attempt, authorize a manufacturing operation or contribute task-success credit.

## Invoke only against a disposable GUI and fixture

Create a fresh, separate KiCad PCB Editor process under a different, restricted Linux OS account, with its own KiCad settings, temporary runtime directory and an **independent copy** of the fixture board. Never point this diagnostic at the active user's KiCad GUI, default `/tmp/kicad/api.sock`, a golden/corpus reference file or a shared `review`/`build` MCP host.

```bash
uv run python -m scripts.attest_reference_pcb_ipc_process \
  --ipc-socket ipc:///absolute/private-test-root/tmp/kicad/api.sock \
  --board-file /absolute/private-test-root/work/fixture.kicad_pcb \
  --sandbox-root /absolute/private-test-root
```

The Linux-specific diagnostic rejects symlinked/unscoped paths and unsafe writable sandbox roots. It checks the real `SO_PEERCRED` Unix socket peer PID/UID, checks the socket, board and sandbox ownership against that peer UID, and requires that peer UID be neither root nor the caller's UID. Where permitted it checks `/proc/PID/exe`; on systems that restrict cross-UID executable reads it can fall back to the process `comm` and command line. The latter are **observations, not cryptographic process identity**, and must never qualify an edit grant. A bounded real KiCad 10 IPC `get_version()` plus `get_board()` response must confirm the expected board basename. Kernel socket identity is then checked again to catch ordinary process/socket replacement during the probe.

A positive result means **`status=observed_isolated_gui`** only, with `approved_for_editing=false`, `attempt_reserved=false`, `executes_agent=false` and `counts_as_task_success=false` in every case. Blocked results use sanitized reason codes and exit 2. Source paths, peer PIDs/UIDs, project content and socket addresses are not copied into the JSON result. A fresh/unknown socket, wrong UID, inaccessible process evidence, first-run GUI wizard, changed socket, unexpected board and unsupported KiCad version must fail closed.

## Known limits and remaining gates

A different UID and process name do **not** prove sandbox containment or authorization of the MCP client: processes can change their `comm`, access permissions may differ, shared temporary paths might be exposed to other local users, and the observer and GUI could race. Some test environments need client-side permission changes on the disposable socket; that is **not** an approved benchmark transport setup. The diagnostic is not a replacement for a protected OS sandbox, access-controlled IPC endpoint, separate provider/agent credential scope, GUI-readiness stage-two verification, a reviewed request/response transcript, server tracing, clean attempt manifests and independent native design validation.

**Keep the reviewed PCB-phase stdio host's existing fail-closed behavior in place.** A separately reviewed, stricter transport policy must be implemented before a PCB editor is made writable by a benchmark agent. The temporary LED fixture is a smoke test, not a serious STM32F072 corpus design and never counts toward #729 or #730.


## Disposable Linux native qualification launcher

For the operator's next benchmark-readiness check, use a **fresh, disposable**
checkout of the independently reviewed source revision, not an active project
or a previous attempt. The launcher uses the locked repository environment
and a uv-managed CPython under the current user's default uv Python directory.
Linux must have KiCad 10, Bubblewrap with working user/PID/network namespaces,
Xvfb and the standard KiCad library templates installed. No packages are
installed by the launcher.

```sh
uv sync --locked --no-dev
.venv/bin/python -m scripts.qualify_reference_native_gui \
  --approved-source-revision <independently-reviewed-40-character-Git-SHA>
```

It copies only the maintained empty-project PCB fixture to a fresh temporary
workspace, starts its own Xvfb and PCB Editor with a cleared environment,
private network namespace, private `/tmp` and read-only checkout/runtime
mounts, and exercises the native readiness check. A wrong board name must be
rejected. The fixture and checkout must remain unchanged. The outer native
session has a 75-second timeout; child editor/display processes are stopped
and the temporary workspace is removed. No existing editor/socket is used.
The launcher refuses a dirty checkout, an existing reference-attempt tree,
a non-reviewed revision, or an incompatible runtime. Blocked runs exit 2.

`status=qualified` records the source revision, fixture SHA-256, measured CLI
version and positive/negative readiness observations. It is **not** a scored
attempt or an attestation of a writable benchmark transport. The result always
has `approved_for_editing=false`, `executes_agent=false`,
`attempt_reserved=false`, and `counts_as_task_success=false`. The existing
Ops PCB preflight remains blocked. Do not pass a provider credential or loosen
namespace restrictions to make this qualification pass. A separately reviewed
bounded agent execution path and complete evidence remain required by #1214.

### Fixed native write and save proof

Add `--verify-write` to the same command to test a single fixed track and save
on the disposable empty fixture. It verifies the Unix IPC peer PID/UID and
full native project identity before both reviewed MCP calls. Only
`pcb_add_track` and `pcb_save` are admitted for this proof. A separate native
KiCad Python reader loads the saved board and checks the exact track geometry;
the parent checks the saved digest and the original fixture/source integrity.
The Linux system Python must provide the native `pcbnew` module. No model or
external MCP session is launched, and general edit authority remains false.
The saved copy is discarded on exit. `fixture_unchanged=false` in this mode
refers to the disposable copy; the tracked source fixture must remain intact.
This is a fixed transport write proof, not a reviewed arbitrary agent-write
session or a reference-board attempt.
