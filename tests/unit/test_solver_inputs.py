"""Native input generation: no caller-controlled command or file names."""

from __future__ import annotations

from kicad_mcp.analysis import solver_inputs as inputs
from kicad_mcp.analysis.solver_provider import DividerProblem, SolverRequest, ThermalPlateProblem


def test_divider_deck_uses_exact_si_parameters_and_fixed_output() -> None:
    request = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=3000)
    )
    bundle = inputs.generate_inputs(request)
    assert set(bundle.files) == {"divider.cir"}
    deck = bundle.files["divider.cir"].decode("ascii")
    assert "V1 in 0 12\n" in deck
    assert "R1 in out 1500\n" in deck
    assert "R2 out 0 3000\n" in deck
    assert "wrdata /output/divider.data v(out)\n" in deck
    assert len(bundle.sha256) == 64
    assert bundle.sha256 == inputs.generate_inputs(request).sha256
    other = SolverRequest(
        problem=DividerProblem(voltage_v=12, series_resistance_ohm=1500, load_resistance_ohm=6000)
    )
    assert bundle.sha256 != inputs.generate_inputs(other).sha256


def test_thermal_mesh_has_real_interior_node_and_correct_boundary_parents() -> None:
    request = SolverRequest(
        problem=ThermalPlateProblem(
            width_m=2,
            height_m=4,
            conductivity_w_m_k=3,
            left_temperature_k=310,
            right_temperature_k=370,
            grid_nodes_per_side=3,
        )
    )
    bundle = inputs.generate_inputs(request)
    assert set(bundle.files) == {
        "case.sif",
        "ELMERSOLVER_STARTINFO",
        "mesh/mesh.header",
        "mesh/mesh.nodes",
        "mesh/mesh.elements",
        "mesh/mesh.boundary",
    }
    assert bundle.files["mesh/mesh.header"] == b"9 8 8\n2\n202 8\n303 8\n"
    nodes = bundle.files["mesh/mesh.nodes"].decode().splitlines()
    assert nodes[4].split() == ["5", "-1", "1", "2", "0"]
    elements = [line.split() for line in bundle.files["mesh/mesh.elements"].decode().splitlines()]
    boundaries = [line.split() for line in bundle.files["mesh/mesh.boundary"].decode().splitlines()]
    assert len(elements) == 8
    assert len(boundaries) == 8
    for boundary in boundaries:
        parent = elements[int(boundary[2]) - 1]
        assert set(boundary[-2:]) <= set(parent[-3:])
    assert boundaries[0] == ["1", "1", "2", "0", "202", "1", "4"]
    assert boundaries[2] == ["3", "2", "3", "0", "202", "3", "6"]
    sif = bundle.files["case.sif"].decode()
    assert "Heat Conductivity = 3\n" in sif
    assert "Temperature = 310\n" in sif
    assert "Temperature = 370\n" in sif
    assert 'Results Directory "/output"' in sif
    assert bundle.files["ELMERSOLVER_STARTINFO"] == b"case.sif\n1\n"
