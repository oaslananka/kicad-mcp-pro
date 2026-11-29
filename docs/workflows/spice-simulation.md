# SPICE Simulation

Use this workflow to simulate the active saved schematic with ngspice, without
exporting a netlist by hand. Every analysis tool accepts an empty
`netlist_path`; when it is omitted, the server exports a SPICE netlist from the
active `.kicad_sch` and runs that. Pass `netlist_path` only to simulate a
pre-existing `.cir` deck instead.

## Goal

Produce a trustworthy first-pass result from the schematic the agent just built:

- a DC operating point from the saved schematic;
- a transient time-series for wiring-level plots;
- an AC sweep or stability estimate for feedback loops.

## Prerequisites

Simulation is a `simulation` / `experimental` profile surface and needs an
ngspice executable. Discovery checks, in order, a configured path, `ngspice` on
`PATH`, then the KiCad-bundled installs:

- `KICAD_MCP_NGSPICE_CLI` (explicit path, wins when set);
- Windows: `C:\Program Files\KiCad\10.0\bin\ngspice.exe` (and 9.0);
- Linux: `/usr/bin/ngspice`, `/usr/local/bin/ngspice`;
- macOS: `/Applications/KiCad/KiCad.app/Contents/MacOS/ngspice`.

When nothing resolves, the tool raises an actionable error telling you to install
KiCad/ngspice or set `KICAD_MCP_NGSPICE_CLI`. See
[troubleshooting](../troubleshooting.md) if discovery misses your install.

### Model files

Literal `.include` / `.inc` references and `.lib "file" section` references
are resolved relative to their source deck (or the referring model file).
For a schematic exported automatically and for persisted MCP simulation
directives, the project directory is the base.
The runner captures supported references before choosing a backend, with
limits of 64 input files, 8 MiB of input data, and eight levels of nesting.
Model files must be inside the project or an explicitly approved model root.
For owner-reviewed libraries outside the project, configure
`KICAD_MCP_NGSPICE_MODEL_ROOTS` in the **server process environment** as a
JSON list of absolute directory paths, for example
`["/opt/approved-spice-models"]`. Do not grant broad filesystem roots.
Project .env files cannot extend this configuration.

This supports a bounded subset of model reference syntax, not every SPICE
dialect. Unsupported reference forms, missing models, cycles and active
control sections are rejected. Only run trusted/reviewed netlists and
models: the snapshot and subprocess timeout are **not an operating-system
sandbox** and do not constrain every simulator file-access mechanism.

## 1. Build a simulatable schematic

Author the source and passives with `sch_build_circuit()` in one pass. The KiCad
`Simulation_SPICE` library supplies the SPICE source symbols; pass its library
name and the exact `symbol_name` KiCad shows (for example a `VDC` DC source for
an operating point, or a sine source for a transient). The `Device` library
supplies `R`, `C`, and `L` passives. Give every source and passive a real numeric
`value` (for example `value="1k"`); the exported netlist writes it verbatim, and
a missing or symbolic value makes the deck unrunnable.

Wires and labels carry connectivity. `probe_nets` names, the `source_ref` of a
DC sweep, and the `output_net`/`feedback_net` of a stability check all refer to
those net names.

```text
sch_build_circuit(
  symbols=[
    {"library": "Simulation_SPICE", "symbol_name": "VDC",
     "x_mm": 50.8, "y_mm": 63.5, "reference": "V1", "value": "5"},
    {"library": "Device", "symbol_name": "R",
     "x_mm": 76.2, "y_mm": 63.5, "reference": "R1", "value": "1k"},
    {"library": "Device", "symbol_name": "C",
     "x_mm": 101.6, "y_mm": 63.5, "reference": "C1", "value": "100n"}
  ],
  wires=[...],
  labels=[{"name": "IN", ...}, {"name": "OUT", ...}]
)
```

## 2. Run the operating point

Call `sim_run_operating_point()` with no `netlist_path`. The empty path triggers
the automatic export from the saved schematic. Pass `probe_nets` to limit the
reported nodes.

```text
sim_run_operating_point(probe_nets=["IN", "OUT"])
```

The result names the backend and netlist, then lists each scalar trace and its
final value:

```text
Operating point analysis (ngspice-cli):
- Netlist: output/simulation/simulation_input.cir
- Log: output/simulation/...
- Data: output/simulation/...
- Scalars: 2
Values:
- in: 5
- out: 2.49999
```

## 3. Run a transient and read the time series

`sim_run_transient(stop_time_s, step_time_s, probe_nets)` takes the stop time
and step in seconds, plus the nets to record. Both are required; `probe_nets`
and `netlist_path` are optional.

```text
sim_run_transient(stop_time_s=0.005, step_time_s=1e-6, probe_nets=["OUT"])
```

The result header names the backend, netlist, log, data, and raw paths. The
body reports the sample count, the time range, and each waveform's first and
last value. Reuse those files for plotting:

- `data_path` holds the numeric rows ngspice emitted;
- `raw_path` holds the raw binary deck;
- `log_path` holds the simulator log.

```text
Transient analysis (ngspice-cli):
- Netlist: output/simulation/simulation_input.cir
- Data: output/simulation/...
- Samples: 5001
- time: 0 -> 0.005
Waveforms:
- out: 0 -> 4.99997
```

## 4. Sweep AC, DC, or check a loop

The same empty-`netlist_path` rule applies to the rest of the family:

- `sim_run_ac_analysis(start_freq_hz, stop_freq_hz, points_per_decade=20, probe_nets=[...])`;
- `sim_run_dc_sweep(source_ref, start_v, stop_v, step_v, probe_nets=[...])`;
- `sim_check_stability(output_net, feedback_net, start_freq_hz=10, stop_freq_hz=1.0e7)`.

`sim_run_ac_analysis()`, `sim_run_dc_sweep()`, and `sim_check_stability()`
responses add a frequency or sweep range and per-trace magnitude/phase. At a
unity-gain crossover, `sim_check_stability()` reports the crossover frequency,
the loop phase there, and an estimated phase margin.

## Safety boundaries

Owner configuration `KICAD_MCP_NGSPICE_ISOLATION=linux-isolated` requires Linux,
a native ELF ngspice executable, and executable system bubblewrap, prlimit and
timeout. It bypasses optional InSpice and refuses unsupported or failed isolation;
it never falls back to ordinary execution. It mounts captured inputs read-only,
allows only three report files and a 64 MiB temporary filesystem to be written
in addition to minimal device access, removes network access and inherited
environment, and sets per-process CPU (up to 10 s), virtual memory (512 MiB),
file (16 MiB), descriptor (64) and wall-time (up to 10 s plus termination grace)
limits. One isolated solver runs at a time in this server process. The default
`trusted-local` retains existing local-engine behavior and is not isolated.
These are bounded execution controls, not an aggregate process-tree quota,
cancellation guarantee, general untrusted-code sandbox or manufacturing proof.
Windows/macOS do not support this isolation mode. Use only approved engines and
models; do not execute untrusted decks.

- Automatic ngspice discovery rejects working-directory executables and
  the runner rejects automatically discovered executables inside project or
  approved model roots. For an intentional custom installation, the owner
  can configure `KICAD_MCP_NGSPICE_CLI` outside project-controlled settings.
  The CLI runs in its private report directory with stdin closed. These
  protections are not executable authenticity checks or an OS sandbox;
  do not execute untrusted SPICE decks or models.

- Treat simulation results as evidence for review, not as fabrication or
  release sign-off; ERC/DRC and the manufacturing gates still decide release.
- Do not state a transient, operating point, or stability claim without the
  actual returned result; a failed run reports an error instead of a value.
- Keep probe nets, source references, and loop nets equal to real schematic net
  names, or the analysis returns no matching trace.

## Follow-up workflows

- [Schematic to PCB](schematic-to-pcb.md) once the circuit behaves as intended;
- [Manufacturing Export](manufacturing-export.md) only after ERC/DRC/DFM review
  and human approval.


## Bounded reference physics

`sim_run_physics_reference` is separate from active-schematic SPICE and board
analysis. It runs a generated DC resistor divider (ngspice) or steady-state
rectangular plate (Elmer), not arbitrary input decks, models, or PCB meshes.
These are reference models with independent analytical checks, never production
or manufacturing sign-off. It does not read or modify KiCad project files.

### Operator setup

On Debian/Ubuntu x86-64 Linux, provide a working cgroup v2 user service manager, `systemd-run`,
`systemctl`, `prlimit`, `bubblewrap`, Python 3, and an approved extracted native
runtime tree. No runtime is downloaded or installed automatically. Verify package
origin, version and executable SHA-256 independently before approving it. The
runtime tree must not be group/world writable or contain escaping symlinks.
The operator is responsible for keeping the approved tree and host libraries
unchanged during execution. The host baseline covers OS and kernel identity,
Debian package inventory, isolation executables and selected core shared library
bytes (plus Fortran and BLAS/LAPACK for Elmer). It does not attest every
dynamically loaded library, the kernel itself, or a hostile host. Reapprove the
host baseline explicitly after a host update.

Create an operator-owned, non-group/world-writable JSON manifest outside any
untrusted project. Each configured engine has `root` (canonical absolute extracted
tree), `version`, `binary_sha256`, `runtime_sha256`, and `host_sha256`
(lowercase 64-digit hex for all digests).
The expected executables are `usr/bin/ngspice` and `usr/bin/ElmerSolver_mpi`
within their respective trees. Calculate the tree hash after reviewing the runtime:

```python
from pathlib import Path
from kicad_mcp.analysis.solver_host import host_digest
from kicad_mcp.analysis.solver_runtime import runtime_digest

print(runtime_digest(Path("/absolute/approved/ngspice-runtime")))
print(host_digest("ngspice"))
```

Example manifest shape (replace all digest placeholders with the verified hashes;
configure only the engines you have approved):

```json
{
  "ngspice": {
    "root": "/absolute/approved/ngspice-runtime",
    "version": "42",
    "binary_sha256": "<verified executable SHA-256>",
    "runtime_sha256": "<verified runtime tree SHA-256>",
    "host_sha256": "<verified host baseline SHA-256>"
  }
}
```

Set these variables in the server environment and reconnect:

```text
KICAD_MCP_PROFILE=simulation
KICAD_MCP_OPERATING_MODE=experimental
KICAD_MCP_PHYSICS_SOLVER_MANIFEST=/absolute/approved/physics-manifest.json
```

### Run a reference case

Call `sim_run_physics_reference` with the following arguments:

```json
{
  "request": {
    "problem": {
      "analysis": "dc_divider",
      "voltage_v": 12,
      "series_resistance_ohm": 1500,
      "load_resistance_ohm": 3000
    }
  },
  "include_artifacts": false
}
```

The independent reference is 8 V. The thermal alternative uses
`analysis: steady_thermal_plate`, width and height in metres, conductivity in
W/(m K), left/right boundary temperatures in K, and 3–41 mesh nodes per side.
The other two boundaries are insulated. The returned temperature field is
row-major and is checked against the analytical linear profile.

The response includes explicit status, normalized inputs and measurements,
engine/version/digests, a reference-only evidence graph on success and
`release_grade: false`. Set `include_artifacts: true` to obtain bounded base64
measurement and diagnostic bytes for independent verification. Diagnostics can
contain local host information; review before sharing. Missing or invalid
configuration returns `unavailable`; no successful evidence is emitted on
failure. The per-user service allows one solve at a time, with bounded memory,
CPU rate, wall time, task count, and shared scratch storage. The current Linux
runtime boundary is experimental and requires a trusted local operator; it is
not a sandbox for hostile engines or same-UID adversaries.
