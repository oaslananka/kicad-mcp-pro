"""Parse bounded native artifacts; a successful exit alone is not evidence."""

from __future__ import annotations

import math
import re

from .solver_inputs import generate_inputs
from .solver_provider import (
    DividerMeasurement,
    DividerProblem,
    SolverMeasurement,
    SolverRequest,
    ThermalMeasurement,
    ThermalPlateProblem,
)

_MAX_BYTES = 1024 * 1024


def _checked_text(data: bytes) -> str:
    if not data or len(data) > _MAX_BYTES or b"\x00" in data:
        raise ValueError("Native output is empty, oversized or contains NUL")
    return data.decode("ascii")


def _parse_divider(problem: DividerProblem, artifact: str, log: str) -> DividerMeasurement:
    rows = artifact.splitlines()
    if len(rows) != 2 or rows[0].split() != ["in", "v(out)"]:
        raise ValueError("Unexpected ngspice operating-point output")
    if re.findall(r"(?m)^No\. of Data Rows\s*:\s*(\d+)\s*$", log) != ["1"]:
        raise ValueError("Missing or ambiguous ngspice operating point")
    if not re.search(r"(?m)^ngspice-[\w.+-]+ done\s*$", log):
        raise ValueError("Missing ngspice completion marker")
    input_v, output_v = map(float, rows[1].split())
    if not math.isclose(input_v, problem.voltage_v, rel_tol=1e-7, abs_tol=1e-9):
        raise ValueError("ngspice input voltage mismatch")
    return DividerMeasurement(voltage_v=output_v)


def _check_coordinates(problem: ThermalPlateProblem, rows: list[str]) -> None:
    n = problem.grid_nodes_per_side
    for i, row in enumerate(rows):
        x, y, z = map(float, row.split())
        expected_x = problem.width_m * (i % n) / (n - 1)
        expected_y = problem.height_m * (i // n) / (n - 1)
        if not (
            math.isclose(x, expected_x, rel_tol=1e-7, abs_tol=1e-12)
            and math.isclose(y, expected_y, rel_tol=1e-7, abs_tol=1e-12)
            and z == 0
        ):
            raise ValueError("Elmer mesh coordinates do not match generated grid")


def _check_topology(problem: ThermalPlateProblem, rows: list[str]) -> None:
    files = generate_inputs(SolverRequest(problem=problem)).files
    expected: list[list[str]] = []
    for line in files["mesh/mesh.elements"].decode("ascii").splitlines():
        _, body, kind, *nodes = line.split()
        expected.append([f"body{body}", kind, *(str(int(node) - 1) for node in nodes)])
    for line in files["mesh/mesh.boundary"].decode("ascii").splitlines():
        _, side, _, _, kind, *nodes = line.split()
        constraint = side if side in {"1", "2"} else "0"
        expected.append([f"Constraint{constraint}", kind, *(str(int(node) - 1) for node in nodes)])
    if [row.split() for row in rows] != expected:
        raise ValueError("Elmer mesh topology does not match generated grid")


def _thermal_frames(rows: list[str], count: int, iterations: int) -> tuple[float, ...]:
    if len(rows) != iterations * (count + 1):
        raise ValueError("Elmer output has incomplete or extra temperature frames")
    values: tuple[float, ...] = ()
    for iteration in range(1, iterations + 1):
        start = (iteration - 1) * (count + 1)
        marker = rows[start].split()
        if len(marker) != 4 or marker[:3] != ["#time", str(iteration), str(iteration)]:
            raise ValueError("Elmer temperature frame sequence mismatch")
        if float(marker[3]) != iteration:
            raise ValueError("Elmer temperature frame time mismatch")
        values = tuple(float(row.strip()) for row in rows[start + 1 : start + count + 1])
        if not all(math.isfinite(value) for value in values):
            raise ValueError("Non-finite Elmer temperature")
    return values


def _convergence(log: str) -> tuple[int, float]:
    if log.count("MAIN: *** Elmer Solver: ALL DONE ***") != 1:
        raise ValueError("Missing or ambiguous Elmer completion marker")
    changes = re.findall(
        r"(?m)^ComputeChange: SS \(ITER=(\d+)\) \(NRM,RELC\): "
        r"\(\s*([\d.Ee+-]+)\s+([\d.Ee+-]+)\s*\) :: heat equation\s*$",
        log,
    )
    if not 2 <= len(changes) <= 5:
        raise ValueError("Elmer steady-state convergence evidence missing")
    for i, (iteration, norm, relative) in enumerate(changes, 1):
        if int(iteration) != i or not (
            math.isfinite(float(norm)) and math.isfinite(float(relative))
        ):
            raise ValueError("Invalid Elmer convergence sequence")
    return len(changes), float(changes[-1][2])


def _parse_thermal(problem: ThermalPlateProblem, artifact: str, log: str) -> ThermalMeasurement:
    iterations, relative = _convergence(log)
    rows = artifact.splitlines()
    n = problem.grid_nodes_per_side
    count = n * n
    cells = 2 * (n - 1) ** 2 + 4 * (n - 1)
    if len(rows) < count + cells + 4:
        raise ValueError("Elmer mesh output truncated")
    if rows[0].split() != [str(count), str(cells), "1", "5", "scalar:", "Temperature"]:
        raise ValueError("Unexpected Elmer mesh or temperature field header")
    if not rows[1].startswith("#File started at:"):
        raise ValueError("Unexpected Elmer file header")
    _check_coordinates(problem, rows[2 : count + 2])
    if rows[count + 2] != "#group all" or rows[count + cells + 3] != "#endgroup all":
        raise ValueError("Elmer mesh group boundaries mismatch")
    _check_topology(problem, rows[count + 3 : count + cells + 3])
    values = _thermal_frames(rows[count + cells + 4 :], count, iterations)
    return ThermalMeasurement(
        temperatures_k=values, iterations=iterations, relative_change=relative
    )


def parse_measurement(request: SolverRequest, artifact: bytes, log: bytes) -> SolverMeasurement:
    """Parse native output after host-verified successful termination.

    Result construction separately checks analytical reference and engine identity.
    """
    problem = SolverRequest.model_validate(request).problem
    text, diagnostics = _checked_text(artifact), _checked_text(log)
    if re.search(r"(?im)^\s*(?:error|fatal)\b", diagnostics):
        raise ValueError("Native solver reported an error")
    if isinstance(problem, DividerProblem):
        return _parse_divider(problem, text, diagnostics)
    return _parse_thermal(problem, text, diagnostics)
