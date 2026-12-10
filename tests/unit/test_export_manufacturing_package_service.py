from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol

import pytest


def _service_module() -> ModuleType:
    spec = importlib.util.find_spec("kicad_mcp.export.manufacturing_package")
    assert spec is not None, "Manufacturing package service module must be extracted"
    return importlib.import_module("kicad_mcp.export.manufacturing_package")


@dataclass
class FakeOutcome:
    name: str
    status: str
    summary: str
    details: list[str]


class ManufacturingPackageService(Protocol):
    async def export(self, **kwargs: object) -> str: ...


def _approval_payload() -> dict[str, str]:
    return {
        "approved_by": "Test Reviewer",
        "approved_at_utc": "2026-08-11T00:00:00Z",
        "approval_scope": "manufacturing release",
    }


def _service(tmp_path: Path):  # type: ignore[no-untyped-def]
    module = _service_module()
    calls: dict[str, list[Any]] = {
        "resolve": [],
        "gerber": [],
        "drill": [],
        "bom": [],
        "pick": [],
        "ipc": [],
        "odb": [],
    }
    output_root = tmp_path / "output"

    def resolve_project_path(path_text: str) -> Path:
        calls["resolve"].append(path_text)
        if path_text == "unsafe.json":
            raise ValueError("unsafe evidence")
        return tmp_path / path_text

    def ensure_output_dir() -> Path:
        output_root.mkdir(parents=True, exist_ok=True)
        return output_root

    def write_export(label: str, variant_name: str | None) -> str:
        calls[label].append(variant_name)
        filenames = {
            "gerber": "gerber/board-F_Cu.gbr",
            "drill": "gerber/board.drl",
            "bom": "bom.csv",
            "pick": "pos/board-pos.csv",
            "ipc": "ipc2581/board.ipc2581",
            "odb": "odb/board.odb",
        }
        path = output_root / filenames[label]
        path.parent.mkdir(parents=True, exist_ok=True)
        content = {
            "bom": (
                "Refs,Value,Footprint,Qty,DNP,LCSC,LCSC Part,MPN,"
                "Manufacturer Part Number,Manufacturer,MFR\n"
                "R1,10k,Device:R,1,,,,,,,\n"
            ),
            "pick": "Ref,Val,Package,PosX,PosY,Rot,Side\nR1,10k,R,10,-10,90,top\n",
        }.get(label, f"{label}:{variant_name}\n")
        path.write_text(content, encoding="utf-8")
        headings = {
            "gerber": "Gerber export completed",
            "drill": "Drill export completed",
            "bom": "BOM exported to",
            "pick": "Pick and place data exported to",
            "ipc": "IPC-2581 exported to",
            "odb": "ODB++ exported to",
        }
        return f"{headings[label]} {path}"

    service = module.ExportManufacturingPackageService(
        resolve_project_path=resolve_project_path,
        ensure_output_dir=ensure_output_dir,
        resolve_variant=lambda requested: requested,
        export_gerber=lambda variant_name: write_export("gerber", variant_name),
        export_drill=lambda variant_name: write_export("drill", variant_name),
        export_bom=lambda variant_name: write_export("bom", variant_name),
        export_pick_and_place=lambda variant_name: write_export("pick", variant_name),
        export_ipc2581=lambda variant_name: write_export("ipc", variant_name),
        export_odb=lambda variant_name: write_export("odb", variant_name),
    )
    return service, calls, output_root


async def _run_export(
    service: ManufacturingPackageService,
    *,
    variant: str = "",
    approval_evidence_path: str = "",
    outcomes: list[FakeOutcome] | None = None,
    ipc_result: str | None = None,
    odb_result: str | None = None,
):
    progress: list[tuple[int, int, str]] = []
    rendered: list[tuple[list[FakeOutcome], str]] = []
    outcomes = outcomes if outcomes is not None else []

    def evaluate_project_gate() -> list[FakeOutcome]:
        return outcomes

    def render_gate_report(values: list[Any], summary: str) -> str:
        rendered.append((values, summary))
        return f"gate::{summary}"

    async def report_progress(current: int, total: int, message: str) -> None:
        progress.append((current, total, message))

    if ipc_result is not None:
        object.__setattr__(service, "export_ipc2581", lambda _variant: ipc_result)
    if odb_result is not None:
        object.__setattr__(service, "export_odb", lambda _variant: odb_result)

    result = await service.export(
        variant=variant,
        approval_evidence_path=approval_evidence_path,
        evaluate_project_gate=evaluate_project_gate,
        render_gate_report=render_gate_report,
        report_progress=report_progress,
    )
    return result, progress, rendered


@pytest.mark.anyio
async def test_package_hard_blocks_failed_gate_before_evidence_or_exports(tmp_path: Path) -> None:
    service, calls, _output_root = _service(tmp_path)
    failed = [FakeOutcome("Schematic", "FAIL", "bad", ["ERC violations: 2"])]

    result, progress, rendered = await _run_export(service, outcomes=failed)

    summary = (
        "- Manufacturing package export is hard-blocked until the full project quality gate passes."
    )
    assert result == f"gate::{summary}"
    assert progress == [(5, 100, "Running full project quality gate...")]
    assert rendered == [(failed, summary)]
    assert calls["resolve"] == []
    assert all(not calls[name] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))


@pytest.mark.anyio
async def test_package_requires_and_validates_approval_evidence_after_gate_pass(
    tmp_path: Path,
) -> None:
    service, calls, _output_root = _service(tmp_path)

    missing, _progress, _rendered = await _run_export(service)
    assert missing == (
        "Manufacturing package export is hard-blocked until "
        "approval_evidence_path is supplied.\n"
        "- Run project_signoff_report() before final release export.\n"
        "- Store reviewer approval in a project-local JSON evidence file."
    )

    unsafe, _progress, _rendered = await _run_export(
        service,
        approval_evidence_path="unsafe.json",
    )
    assert "Manufacturing evidence path is invalid: unsafe evidence" in unsafe

    incomplete_path = tmp_path / ".kicad-mcp" / "manufacturing_approval.json"
    incomplete_path.parent.mkdir(parents=True)
    incomplete_path.write_text(json.dumps({"approved_by": "Reviewer"}), encoding="utf-8")
    incomplete, _progress, _rendered = await _run_export(
        service,
        approval_evidence_path=".kicad-mcp/manufacturing_approval.json",
    )
    assert "Manufacturing evidence is missing: approved_at_utc, approval_scope" in incomplete
    assert all(not calls[name] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))


@pytest.mark.anyio
async def test_package_preserves_explicit_variant_progress_report_and_artifacts(
    tmp_path: Path,
) -> None:
    service, calls, output_root = _service(tmp_path)
    evidence_path = tmp_path / ".kicad-mcp" / "manufacturing_approval.json"
    evidence_path.parent.mkdir(parents=True)
    board = tmp_path / "board.kicad_pcb"
    board.write_text("board", encoding="utf-8")
    payload = _approval_payload() | {
        "approved_project_files": [
            {"path": board.name, "sha256": hashlib.sha256(board.read_bytes()).hexdigest()}
        ]
    }
    evidence_path.write_text(json.dumps(payload), encoding="utf-8")

    result, progress, rendered = await _run_export(
        service,
        variant=" lite ",
        approval_evidence_path=".kicad-mcp/manufacturing_approval.json",
    )

    assert rendered == []
    assert progress == [
        (5, 100, "Running full project quality gate..."),
        (25, 100, "Exporting Gerbers..."),
        (45, 100, "Exporting drill files..."),
        (65, 100, "Exporting BOM..."),
        (85, 100, "Exporting pick-and-place data..."),
        (100, 100, "Manufacturing package complete."),
    ]
    for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"):
        assert calls[name] == ["lite"]
    assert "Gerber export completed" in result
    assert "Drill export completed" in result
    assert "BOM exported to" in result
    assert "Pick and place data exported to" in result
    assert "IPC-2581 exported to" in result
    assert "ODB++ exported to" in result
    assert "Manufacturing release evidence:" in result

    report_path = output_root / "manufacturing_release_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["schema_version"] == "manufacturing_release.v1"
    assert report["variant"] == "lite"
    assert report["assembly"] == {
        "coordinate_units": "mm",
        "population": "exclude_dnp",
        "reference_count": 1,
    }
    assert report["approval_evidence_path"] == str(evidence_path)
    assert report["approval_evidence"]["approved_by"] == "Test Reviewer"
    assert report["quality_gate"] == []
    assert len(report["export_results"]) == 6
    assert report["artifacts"]
    assert all(
        {"path", "relative_path", "size_bytes", "sha256"} <= set(item)
        for item in report["artifacts"]
    )


@pytest.mark.anyio
async def test_package_omits_unsupported_optional_manufacturing_formats(tmp_path: Path) -> None:
    service, _calls, _output_root = _service(tmp_path)
    evidence_path = tmp_path / "approval.json"
    board = tmp_path / "board.kicad_pcb"
    board.write_text("board", encoding="utf-8")
    payload = _approval_payload() | {
        "approved_project_files": [
            {"path": board.name, "sha256": hashlib.sha256(board.read_bytes()).hexdigest()}
        ]
    }
    evidence_path.write_text(json.dumps(payload), encoding="utf-8")

    result, _progress, _rendered = await _run_export(
        service,
        approval_evidence_path="approval.json",
        ipc_result="IPC-2581 export is not supported by the detected KiCad CLI.",
        odb_result="ODB++ export is not supported by the detected KiCad CLI.",
    )

    assert "IPC-2581 export is not supported" not in result
    assert "ODB++ export is not supported" not in result
    report = json.loads(
        (tmp_path / "output" / "manufacturing_release_report.json").read_text(encoding="utf-8")
    )
    assert all("not supported" not in item for item in report["export_results"])


@pytest.mark.anyio
async def test_package_revalidates_approved_project_file_digests_at_export_boundary(
    tmp_path: Path,
) -> None:
    import hashlib

    service, calls, _output_root = _service(tmp_path)
    board = tmp_path / "board.kicad_pcb"
    board.write_text("approved-state\n", encoding="utf-8")
    approval = _approval_payload() | {
        "approved_project_files": [
            {
                "path": "board.kicad_pcb",
                "sha256": hashlib.sha256(board.read_bytes()).hexdigest(),
            }
        ]
    }
    evidence_path = tmp_path / "approval.json"
    evidence_path.write_text(json.dumps(approval), encoding="utf-8")
    board.write_text("changed-after-approval\n", encoding="utf-8")

    result, _progress, _rendered = await _run_export(
        service, approval_evidence_path="approval.json"
    )

    assert "approved project file digest mismatch" in result
    assert all(not calls[name] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))


@pytest.mark.anyio
async def test_package_rejects_project_file_added_after_bound_approval(tmp_path: Path) -> None:
    import hashlib

    service, calls, _output_root = _service(tmp_path)
    board = tmp_path / "board.kicad_pcb"
    schematic = tmp_path / "board.kicad_sch"
    board.write_text("board\n", encoding="utf-8")
    schematic.write_text("schematic\n", encoding="utf-8")
    approved_files = [
        {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in (board, schematic)
    ]
    tree = hashlib.sha256()
    for item in approved_files:
        tree.update(item["path"].encode("utf-8"))
        tree.update(b"\0")
        tree.update(item["sha256"].encode("ascii"))
        tree.update(b"\n")
    approval = _approval_payload() | {
        "approved_project_files": approved_files,
        "project_state_digest": f"sha256:{tree.hexdigest()}",
    }
    evidence_path = tmp_path / "approval.json"
    evidence_path.write_text(json.dumps(approval), encoding="utf-8")
    (tmp_path / "unreviewed.kicad_dru").write_text("rules\n", encoding="utf-8")

    result, _progress, _rendered = await _run_export(
        service, approval_evidence_path="approval.json"
    )

    assert "approved project state digest mismatch" in result
    assert all(not calls[name] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))


@pytest.mark.anyio
async def test_reference_approval_filename_requires_project_state_bindings(tmp_path: Path) -> None:
    service, calls, _output_root = _service(tmp_path)
    evidence_path = tmp_path / "reference-manufacturing-approval.json"
    evidence_path.write_text(json.dumps(_approval_payload()), encoding="utf-8")

    result, _progress, _rendered = await _run_export(
        service, approval_evidence_path="reference-manufacturing-approval.json"
    )

    assert "reference approval requires bound project state" in result
    assert all(not calls[name] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))


@pytest.mark.anyio
@pytest.mark.parametrize(
    "approved_files, expected",
    [
        ([], "approved project files are invalid"),
        (["bad"], "approved project files are invalid"),
        ([{"path": 1, "sha256": "0" * 64}], "approved project files are invalid"),
        ([{"path": "board.kicad_pcb", "sha256": "bad"}], "approved project files are invalid"),
        (
            [
                {"path": "board.kicad_pcb", "sha256": "0" * 64},
                {"path": "board.kicad_pcb", "sha256": "0" * 64},
            ],
            "approved project files are invalid",
        ),
    ],
)
async def test_package_rejects_malformed_bound_file_manifests(
    tmp_path: Path, approved_files: object, expected: str
) -> None:
    service, calls, _output_root = _service(tmp_path)
    evidence_path = tmp_path / "approval.json"
    evidence_path.write_text(
        json.dumps(_approval_payload() | {"approved_project_files": approved_files}),
        encoding="utf-8",
    )

    result, _progress, _rendered = await _run_export(
        service, approval_evidence_path="approval.json"
    )

    assert expected in result
    assert result.splitlines() == [
        "Manufacturing evidence approved project files are invalid.",
        "- Manufacturing export stopped before artifact generation.",
        "- Obtain fresh human approval for the current project state.",
    ]
    assert all(not calls[name] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))


@pytest.mark.anyio
async def test_package_rejects_invalid_bound_state_digest(tmp_path: Path) -> None:
    import hashlib

    service, calls, _output_root = _service(tmp_path)
    board = tmp_path / "board.kicad_pcb"
    board.write_text("board\n", encoding="utf-8")
    approved_files = [
        {"path": board.name, "sha256": hashlib.sha256(board.read_bytes()).hexdigest()}
    ]
    evidence_path = tmp_path / "approval.json"
    evidence_path.write_text(
        json.dumps(
            _approval_payload()
            | {"approved_project_files": approved_files, "project_state_digest": "not-a-digest"}
        ),
        encoding="utf-8",
    )

    result, _progress, _rendered = await _run_export(
        service, approval_evidence_path="approval.json"
    )

    assert "approved project state digest is invalid" in result
    assert all(not calls[name] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))


@pytest.mark.anyio
async def test_package_rejects_invalid_project_root_for_bound_manifest(tmp_path: Path) -> None:
    import hashlib

    service, calls, _output_root = _service(tmp_path)
    board = tmp_path / "board.kicad_pcb"
    board.write_text("board\n", encoding="utf-8")
    evidence_path = tmp_path / "approval.json"
    evidence_path.write_text(
        json.dumps(
            _approval_payload()
            | {
                "approved_project_files": [
                    {"path": board.name, "sha256": hashlib.sha256(board.read_bytes()).hexdigest()}
                ]
            }
        ),
        encoding="utf-8",
    )
    original_resolver = service.resolve_project_path
    object.__setattr__(
        service,
        "resolve_project_path",
        lambda text: (
            (_ for _ in ()).throw(ValueError("root unavailable"))
            if text == "."
            else original_resolver(text)
        ),
    )

    result, _progress, _rendered = await _run_export(
        service, approval_evidence_path="approval.json"
    )

    assert "project root is invalid" in result
    assert all(not calls[name] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))


@pytest.mark.anyio
async def test_ordinary_approval_requires_bound_state(tmp_path: Path) -> None:
    service, calls, _ = _service(tmp_path)
    (tmp_path / "approval.json").write_text(json.dumps(_approval_payload()), encoding="utf-8")
    result, _, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "requires bound project state evidence" in result
    assert all(not calls[name] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))


@pytest.mark.anyio
async def test_manufacturing_approval_rejects_changed_variant_sidecar(tmp_path: Path) -> None:
    service, calls, _ = _service(tmp_path)
    board = tmp_path / "board.kicad_pcb"
    board.write_text("board", encoding="utf-8")
    sidecar = tmp_path / ".kicad-mcp" / "variants.json"
    sidecar.parent.mkdir()
    sidecar.write_text("changed", encoding="utf-8")
    payload = _approval_payload() | {
        "approved_project_files": [
            {"path": ".kicad-mcp/variants.json", "sha256": hashlib.sha256(b"before").hexdigest()},
            {"path": "board.kicad_pcb", "sha256": hashlib.sha256(board.read_bytes()).hexdigest()},
        ]
    }
    (tmp_path / "approval.json").write_text(json.dumps(payload), encoding="utf-8")
    result, _, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "file digest mismatch" in result
    assert not calls["gerber"]


def _bound_approval(tmp_path: Path) -> None:
    board = tmp_path / "board.kicad_pcb"
    board.write_text("board", encoding="utf-8")
    payload = _approval_payload() | {
        "approved_project_files": [
            {"path": board.name, "sha256": hashlib.sha256(board.read_bytes()).hexdigest()}
        ]
    }
    (tmp_path / "approval.json").write_text(json.dumps(payload), encoding="utf-8")


@pytest.mark.anyio
@pytest.mark.parametrize("reply", ["Gerber export failed: CLI error", "Gerber export completed"])
async def test_package_requires_success_and_fresh_artifacts(tmp_path: Path, reply: str) -> None:
    service, calls, output = _service(tmp_path)
    _bound_approval(tmp_path)
    object.__setattr__(service, "export_gerber", lambda _: reply)
    result, progress, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "failed" in result.lower()
    assert not (output / "manufacturing_release_report.json").exists()
    assert not calls["drill"]
    assert not any(message == "Manufacturing package complete." for _, _, message in progress)


@pytest.mark.anyio
async def test_package_never_inventories_unrelated_output_files(tmp_path: Path) -> None:
    service, _, output = _service(tmp_path)
    _bound_approval(tmp_path)
    output.mkdir()
    unrelated = output / "private-notes.txt"
    unrelated.write_text("not manufacturing", encoding="utf-8")
    result, _, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "Manufacturing release evidence:" in result
    report = json.loads((output / "manufacturing_release_report.json").read_text())
    assert len(report["artifacts"]) == 6
    assert all(item["relative_path"] != unrelated.name for item in report["artifacts"])


@pytest.mark.anyio
async def test_package_refuses_existing_fabrication_without_overwrite(tmp_path: Path) -> None:
    service, calls, output = _service(tmp_path)
    _bound_approval(tmp_path)
    old = output / "gerber" / "old.gbr"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    result, _, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "existing" in result.lower()
    assert not calls["gerber"]
    assert old.read_bytes() == b"old"
    assert not (output / "manufacturing_release_report.json").exists()


@pytest.mark.anyio
async def test_package_rechecks_approval_after_all_exports(tmp_path: Path) -> None:
    service, _, output = _service(tmp_path)
    _bound_approval(tmp_path)
    original = service.export_odb

    def changed(variant: str | None) -> str:
        result = original(variant)
        (tmp_path / "board.kicad_pcb").write_text("changed", encoding="utf-8")
        return result

    object.__setattr__(service, "export_odb", changed)
    result, _, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "file digest mismatch" in result
    assert not (output / "manufacturing_release_report.json").exists()


@pytest.mark.anyio
async def test_package_does_not_treat_supported_optional_failure_as_success(tmp_path: Path) -> None:
    service, calls, output = _service(tmp_path)
    _bound_approval(tmp_path)
    result, _, _ = await _run_export(
        service, approval_evidence_path="approval.json", ipc_result="IPC-2581 export failed: CLI"
    )
    assert "failed (ipc)" in result
    assert not calls["odb"]
    assert not (output / "manufacturing_release_report.json").exists()
    assert not (output / ".manufacturing-package-in-progress").exists()
    assert (output / ".manufacturing-package-incomplete").is_dir()


@pytest.mark.anyio
async def test_package_refuses_another_in_progress_export(tmp_path: Path) -> None:
    service, calls, output = _service(tmp_path)
    _bound_approval(tmp_path)
    lock = output / ".manufacturing-package-in-progress"
    lock.mkdir(parents=True)
    result, _, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "existing export lock" in result
    assert not calls["gerber"]
    assert lock.is_dir()


@pytest.mark.anyio
async def test_package_pins_active_variant_in_all_exports_and_report(tmp_path: Path) -> None:
    service, calls, output_root = _service(tmp_path)
    _bound_approval(tmp_path)
    resolutions = []

    def resolve(requested: str | None) -> str:
        resolutions.append(requested)
        return "lite"

    object.__setattr__(service, "resolve_variant", resolve)
    result, _, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "Manufacturing release evidence:" in result
    assert resolutions == [None]
    assert all(calls[name] == ["lite"] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))
    report = json.loads(
        (output_root / "manufacturing_release_report.json").read_text(encoding="utf-8")
    )
    assert report["variant"] == "lite"


@pytest.mark.anyio
async def test_package_rejects_invalid_variant_before_outputs(tmp_path: Path) -> None:
    service, calls, output = _service(tmp_path)
    _bound_approval(tmp_path)

    def resolve(_requested: str | None) -> str:
        raise ValueError("unknown variant")

    object.__setattr__(service, "resolve_variant", resolve)
    result, _, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "invalid variant selection: unknown variant" in result
    assert not output.exists()
    assert all(not calls[name] for name in ("gerber", "drill", "bom", "pick", "ipc", "odb"))


@pytest.mark.parametrize(
    ("bom", "cpl"),
    [
        (
            (
                "Refs,Value,Footprint,Qty,DNP,LCSC,LCSC Part,MPN,"
                "Manufacturer Part Number,Manufacturer,MFR\n"
                "R1,10k,Device:R,1,,,,,,,\n"
            ),
            "R2,10k,R,10,-10,90,top\n",
        ),
        (
            (
                "Refs,Value,Footprint,Qty,DNP,LCSC,LCSC Part,MPN,"
                "Manufacturer Part Number,Manufacturer,MFR\n"
                "R1,10k,Device:R,1,,,,,,,\n"
            ),
            "R1,10k,R,NaN,-10,90,top\n",
        ),
        (
            (
                "Refs,Value,Footprint,Qty,DNP,LCSC,LCSC Part,MPN,"
                "Manufacturer Part Number,Manufacturer,MFR\n"
                "R1,10k,Device:R,1,DNP,,,,,,\n"
            ),
            "R1,10k,R,10,-10,90,top\n",
        ),
        (
            (
                "Refs,Value,Footprint,Qty,DNP,LCSC,LCSC Part,MPN,"
                "Manufacturer Part Number,Manufacturer,MFR\n"
                ""
            ),
            "",
        ),
    ],
)
def test_assembly_evidence_rejects_invalid_population_or_coordinates(
    tmp_path: Path, bom: str, cpl: str
) -> None:
    module = _service_module()
    b = tmp_path / "bom.csv"
    p = tmp_path / "board-pos.csv"
    b.write_text(bom, encoding="utf-8")
    p.write_text("Ref,Val,Package,PosX,PosY,Rot,Side\n" + cpl, encoding="utf-8")
    with pytest.raises(ValueError):
        module._assembly_reference_count(b, p)


@pytest.mark.anyio
async def test_package_refuses_mismatched_assembly_before_release_report(tmp_path: Path) -> None:
    service, _, output = _service(tmp_path)
    _bound_approval(tmp_path)
    original = service.export_pick_and_place

    def mismatched(variant: str | None) -> str:
        reply = original(variant)
        (output / "pos" / "board-pos.csv").write_text(
            "Ref,Val,Package,PosX,PosY,Rot,Side\nR2,10k,R,10,-10,90,top\n",
            encoding="utf-8",
        )
        return reply

    object.__setattr__(service, "export_pick_and_place", mismatched)
    result, progress, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "BOM/CPL population mismatch" in result
    assert "No release report published" in result
    assert not (output / "manufacturing_release_report.json").exists()
    assert not any(message == "Manufacturing package complete." for _, _, message in progress)
    from kicad_mcp.manufacturing.release_evidence import verified_release_files

    assert (output / ".manufacturing-package-incomplete").is_dir()
    with pytest.raises(ValueError, match="incomplete package export"):
        verified_release_files(output)


@pytest.mark.parametrize("condition", ["missing", "oversized", "duplicate_header", "wrong_header"])
def test_assembly_rows_refuse_unsafe_or_invalid_input(tmp_path: Path, condition: str) -> None:
    module = _service_module()
    path = tmp_path / "assembly.csv"
    if condition == "oversized":
        with path.open("wb") as stream:
            stream.truncate(16 * 1024 * 1024 + 1)
    elif condition == "duplicate_header":
        path.write_text("Ref,Ref\nR1,R2\n", encoding="utf-8")
    elif condition == "wrong_header":
        path.write_text("Ref,Other\nR1,10k\n", encoding="utf-8")
    with pytest.raises(ValueError, match="assembly artifact|size limit|CSV columns"):
        module._assembly_rows(path, {"Ref", "Value"})


@pytest.mark.anyio
async def test_package_refuses_existing_incomplete_marker_without_exports(tmp_path: Path) -> None:
    service, calls, output = _service(tmp_path)
    _bound_approval(tmp_path)
    (output / ".manufacturing-package-incomplete").mkdir(parents=True)
    result, _, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "incomplete package export" in result
    assert not calls["gerber"]


@pytest.mark.anyio
async def test_package_refuses_unsafe_placement_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, _, output = _service(tmp_path)
    _bound_approval(tmp_path)
    module = _service_module()
    monkeypatch.setattr(module, "safe_export_tree", lambda path: path != output / "pos")
    result, _, _ = await _run_export(service, approval_evidence_path="approval.json")
    assert "Unsafe placement output directory" in result
    assert (output / ".manufacturing-package-incomplete").is_dir()
    assert not (output / "manufacturing_release_report.json").exists()
