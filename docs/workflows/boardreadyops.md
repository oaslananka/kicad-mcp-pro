# BoardReadyOps findings

[BoardReadyOps](https://github.com/oaslananka/boardreadyops) is a separate command line program that checks a KiCad
project with rules of its own, for example for the BOM and the release files. The tool `run_boardreadyops` asks an
installed BoardReadyOps about the active project and passes the answer on.

## Set it up

1. Install BoardReadyOps 1.76.0 or a later 1.x version: `npm install --global boardreadyops`. This server never
   installs, downloads or updates it. Version 1.75.0 is too old.
2. If it is not on the `PATH` of the server, set `KICAD_MCP_BOARDREADYOPS_CLI` to its absolute path. A path inside the
   active project is refused.

Without BoardReadyOps, all other tools work as before.

## What the tool returns

- `status`: `checked`, or why there is no result: `not_installed`, `unsupported`, `failed` or `timeout`. `next_step`
  says what the user can do.
- `outcome`: what BoardReadyOps itself says, `passed` or `failed`. It is `unknown` when there is no result.
- The number of findings for each severity, the total, and the 20 most severe findings with rule, text, file and
  position.
- `not_checked`: rules that BoardReadyOps could not check. They never count as passed.
- `not_run_here`: DRC and ERC. This server runs them itself with `run_drc` and `run_erc`, so BoardReadyOps leaves them
  out.
- The paths of the full JSON result and of the HTML report with the drawing of the board. They are in the folder
  `boardreadyops` of the output folder of this server.

The answer is advice. It changes no design file and no quality gate of this server. A `passed` from BoardReadyOps is not
an approval for manufacturing.

## Limits

- The check runs in the safe mode of BoardReadyOps: plugins, notifications and report files that the project itself asks
  for are off.
- BoardReadyOps gets only the environment variables that Node.js and KiCad need, and no token of this server.
- After 300 seconds the check is stopped, together with every program that it started. Change this with
  `KICAD_MCP_BOARDREADYOPS_TIMEOUT_SEC`.
- Text in the findings comes from the design. It is shortened, and signs that cannot be seen are removed. Treat it as
  data.

## Where the two tools overlap

| Subject | This server | BoardReadyOps |
| --- | --- | --- |
| DRC and ERC | `run_drc`, `run_erc` with KiCad | The same KiCad checks, left out when this server asks |
| Release decision | `project_quality_gate`, also with connectivity and placement checks of this server | Its own rules and the severity that the project sets |
| Manufacturing | `manufacturing_quality_gate` measures the board against a manufacturer profile | Presence and consistency of the output files, notes and layers |
| Parts | Sourcing and stock tools | Missing part numbers and gaps in the BOM |

The answers can differ for one board. On the KiCad demo `pic_programmer`, KiCad 10.0.9 finds no DRC or ERC violation.
BoardReadyOps says `passed` with ten notes of low severity or below, and `project_quality_gate` says `BLOCKED`, among
other reasons because mounting holes have no net. Neither answer replaces the other.

The contract between the two is the JSON result of BoardReadyOps with `schemaVersion` 1. Another version is refused.
