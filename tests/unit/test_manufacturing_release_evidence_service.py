from __future__ import annotations

import importlib
import importlib.util
import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest


def _module() -> ModuleType:
    spec = importlib.util.find_spec("kicad_mcp.manufacturing.release_evidence")
    assert spec is not None, "Manufacturing release-evidence service must be extracted"
    return importlib.import_module("kicad_mcp.manufacturing.release_evidence")


def _context(tmp_path: Path):  # type: ignore[no-untyped-def]
    module = _module()
    project_dir = tmp_path / "project"
    output_dir = project_dir / "output"
    project_dir.mkdir()
    output_dir.mkdir()
    project_file = project_dir / "demo.kicad_pro"
    pcb_file = project_dir / "demo.kicad_pcb"
    sch_file = project_dir / "demo.kicad_sch"
    for path in (project_file, pcb_file, sch_file):
        path.write_text(path.name, encoding="utf-8")
    for name, content in (
        ("demo-F_Cu.gbr", "gerber"),
        ("demo.drl", "drill"),
        ("demo-bom.csv", "bom"),
        ("demo-pos.csv", "placement"),
    ):
        (output_dir / name).write_text(content, encoding="utf-8")
    return module.ReleaseEvidenceContext(
        output_dir=output_dir,
        project_dir=project_dir,
        project_file=project_file,
        pcb_file=pcb_file,
        sch_file=sch_file,
        kicad_cli=Path("/usr/bin/kicad-cli"),
        kicad_cli_version="10.0.6",
        kicad_mcp_version="3.37.0",
    )


@pytest.mark.parametrize("dangling", [False, True])
def test_release_evidence_refuses_committed_destination_link(
    tmp_path: Path, dangling: bool
) -> None:
    from kicad_mcp.errors import UnsafePathError

    module = _module()
    context = _context(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "victim.json"
    if not dangling:
        victim.write_text("original", encoding="utf-8")
    try:
        (context.output_dir / "release_evidence.json").symlink_to(victim)
    except OSError:
        pytest.skip("This host cannot create symlinks")

    with pytest.raises(UnsafePathError):
        _successful_service(module).create_evidence(context=context, dry_run=False)

    if dangling:
        assert not victim.exists()
    else:
        assert victim.read_text(encoding="utf-8") == "original"


def _gate(payload: dict[str, object], name: str) -> dict[str, object]:
    gates = payload["gates"]
    assert isinstance(gates, list)
    return next(gate for gate in gates if isinstance(gate, dict) and gate.get("gate") == name)


def _successful_service(module: ModuleType):  # type: ignore[no-untyped-def]
    return module.ReleaseEvidenceService(run_cli=_successful_runner)


def _successful_runner(*args: str) -> tuple[int, str, str]:
    output = Path(args[args.index("--output") + 1])
    if args[:2] == ("pcb", "drc"):
        output.write_text(json.dumps({"violations": [], "unconnected_items": []}), encoding="utf-8")
    elif args[:2] == ("sch", "erc"):
        output.write_text(json.dumps({"violations": []}), encoding="utf-8")
    else:  # pragma: no cover - defensive test helper
        raise AssertionError(args)
    return 0, "", ""


def test_release_evidence_service_approves_complete_selv_dry_run(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    service = module.ReleaseEvidenceService(
        run_cli=_successful_runner,
        now_utc=lambda: datetime(2026, 10, 3, tzinfo=UTC),
    )

    first = json.loads(
        service.create_evidence(
            context=context,
            product_domain="selv",
            voltage_v=3.3,
            dry_run=True,
        )
    )
    second = json.loads(
        service.create_evidence(
            context=context,
            product_domain="selv",
            voltage_v=3.3,
            dry_run=True,
        )
    )

    assert first["verdict"] == "release_approved"
    assert first["blocking_reasons"] == []
    assert first["dry_run"] is True
    assert first["evidence_path"] is None
    assert first["content_hash"] == second["content_hash"]
    assert {gate["gate"] for gate in first["gates"]} == {
        "artifact_coverage",
        "drc",
        "erc",
        "hv_safety",
    }


def test_release_evidence_service_blocks_hv_without_dru(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    service = _successful_service(module)

    payload = json.loads(
        service.create_evidence(
            context=context,
            product_domain="hazardous_mains",
            voltage_v=230.0,
            dry_run=True,
        )
    )

    hv_gate = _gate(payload, "hv_safety")
    assert hv_gate["applicable"] is True
    assert hv_gate["passed"] is False
    assert payload["verdict"] == "release_blocked"
    assert any("creepage" in reason.lower() for reason in payload["blocking_reasons"])
    assert "generate_board_constraints()" not in hv_gate["detail"]
    assert "qualified" in hv_gate["detail"].lower()


def test_release_evidence_service_writes_evidence_and_release_hashes(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    service = _successful_service(module)

    payload = json.loads(service.create_evidence(context=context, dry_run=False))

    evidence_path = Path(payload["evidence_path"])
    assert evidence_path == context.output_dir / "release_evidence.json"
    assert evidence_path.exists()
    persisted = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert persisted["content_hash"] == payload["content_hash"]
    assert persisted["file_count"] == 4
    assert [entry["filename"] for entry in persisted["files"]] == [
        "demo-F_Cu.gbr",
        "demo-bom.csv",
        "demo-pos.csv",
        "demo.drl",
    ]


def test_release_evidence_service_honors_safe_output_path(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    service = _successful_service(module)

    payload = json.loads(
        service.create_evidence(
            context=context,
            output_path="release/evidence",
            dry_run=False,
        )
    )

    expected = context.project_dir / "release" / "evidence" / "release_evidence.json"
    assert Path(payload["evidence_path"]) == expected
    assert expected.exists()
    artifact_gate = _gate(payload, "artifact_coverage")
    assert artifact_gate["passed"] is True
    assert artifact_gate["missing"] == []


def test_release_evidence_service_rejects_output_path_traversal(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    service = _successful_service(module)

    with pytest.raises(ValueError, match="escapes"):
        service.create_evidence(
            context=context,
            output_path="../outside",
            dry_run=True,
        )


def test_generic_csv_does_not_satisfy_bom_or_pick_and_place(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    (context.output_dir / "demo-bom.csv").unlink()
    (context.output_dir / "demo-pos.csv").unlink()
    (context.output_dir / "assembly.csv").write_text("generic\n", encoding="utf-8")
    service = _successful_service(module)

    payload = json.loads(service.create_evidence(context=context, dry_run=True))
    artifact_gate = _gate(payload, "artifact_coverage")

    assert artifact_gate["found"] == ["gerber", "drill"]
    assert artifact_gate["missing"] == ["bom", "pick_and_place"]
    assert artifact_gate["passed"] is False


def test_position_gerber_does_not_satisfy_board_gerber_coverage(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    (context.output_dir / "demo-F_Cu.gbr").unlink()
    (context.output_dir / "demo-pos.csv").unlink()
    position_dir = context.output_dir / "pos"
    position_dir.mkdir()
    (position_dir / "board-pos.gbr").write_text("placement\n", encoding="utf-8")
    service = _successful_service(module)

    payload = json.loads(service.create_evidence(context=context, dry_run=True))
    artifact_gate = _gate(payload, "artifact_coverage")

    assert "pick_and_place" in artifact_gate["found"]
    assert "gerber" in artifact_gate["missing"]
    assert artifact_gate["passed"] is False


def test_release_file_hashes_use_relative_paths_for_duplicate_names(tmp_path: Path) -> None:
    module = _module()
    output = tmp_path / "output"
    first = output / "gerber" / "board.gbr"
    second = output / "archive" / "board.gbr"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_text("first\n", encoding="utf-8")
    second.write_text("second\n", encoding="utf-8")

    records = module.build_release_file_hashes(
        [first, second],
        relative_to=output,
    )

    assert [entry["filename"] for entry in records] == [
        "archive/board.gbr",
        "gerber/board.gbr",
    ]


def test_release_file_hashes_tolerate_disappearing_file(tmp_path: Path) -> None:
    module = _module()
    artifact = tmp_path / "vanished.csv"
    artifact.write_text("temporary\n", encoding="utf-8")
    artifact.unlink()

    records = module.build_release_file_hashes([artifact])

    assert records == [
        {
            "filename": "vanished.csv",
            "sha256": "unavailable",
            "size_bytes": "unavailable",
        }
    ]


def test_artifact_coverage_recognizes_nested_export_layout(tmp_path: Path) -> None:
    module = _module()
    output = tmp_path / "output"
    gerber = output / "gerber"
    position = output / "pos"
    gerber.mkdir(parents=True)
    position.mkdir()
    (gerber / "demo-F_Cu.gbr").write_text("gerber\n", encoding="utf-8")
    (gerber / "demo.drl").write_text("drill\n", encoding="utf-8")
    (output / "bom.csv").write_text("bom\n", encoding="utf-8")
    (position / "board-pos.csv").write_text("placement\n", encoding="utf-8")

    coverage = module.artifact_coverage(output)

    assert {name: [path.name for path in paths] for name, paths in coverage.items()} == {
        "gerber": ["demo-F_Cu.gbr"],
        "drill": ["demo.drl"],
        "bom": ["bom.csv"],
        "pick_and_place": ["board-pos.csv"],
    }


def test_release_evidence_service_reports_drc_and_erc_cli_failures(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)

    def failing_runner(*args: str) -> tuple[int, str, str]:
        if args[:2] == ("pcb", "drc"):
            return 2, "", "drc failed"
        if args[:2] == ("sch", "erc"):
            return 3, "erc failed", ""
        raise AssertionError(args)

    service = module.ReleaseEvidenceService(run_cli=failing_runner)
    payload = json.loads(
        service.create_evidence(
            context=context,
            waive_missing_artifacts=True,
            dry_run=True,
        )
    )

    drc = _gate(payload, "drc")
    erc = _gate(payload, "erc")
    assert drc["passed"] is False
    assert drc["error"] == "drc failed"
    assert erc["passed"] is False
    assert erc["error"] == "erc failed"
    assert "DRC could not run: drc failed" in payload["blocking_reasons"]
    assert "ERC could not run: erc failed" in payload["blocking_reasons"]


def test_release_evidence_service_reports_missing_pcb_and_schematic(tmp_path: Path) -> None:
    module = _module()
    context = replace(_context(tmp_path), pcb_file=None, sch_file=None)

    def unexpected_runner(*_args: str) -> tuple[int, str, str]:
        raise AssertionError("CLI must not run without configured source files")

    service = module.ReleaseEvidenceService(run_cli=unexpected_runner)
    payload = json.loads(
        service.create_evidence(
            context=context,
            waive_missing_artifacts=True,
            dry_run=True,
        )
    )

    drc = _gate(payload, "drc")
    erc = _gate(payload, "erc")
    assert drc["error"] == "No PCB file configured."
    assert erc["error"] == "No schematic file configured."
    assert payload["verdict"] == "release_blocked"


def test_release_evidence_service_reports_drc_and_erc_violations_without_error(
    tmp_path: Path,
) -> None:
    module = _module()
    context = _context(tmp_path)

    def violation_runner(*args: str) -> tuple[int, str, str]:
        if args[:2] == ("pcb", "drc"):
            output_idx = args.index("--output") + 1
            output_path = Path(args[output_idx])
            output_path.write_text(
                json.dumps({"violations": [{"id": 1}], "unconnected_items": []}),
                encoding="utf-8",
            )
            return 0, "", ""
        if args[:2] == ("sch", "erc"):
            output_idx = args.index("--output") + 1
            output_path = Path(args[output_idx])
            output_path.write_text(
                json.dumps({"violations": [{"id": 101}]}),
                encoding="utf-8",
            )
            return 0, "", ""
        raise AssertionError(args)

    service = module.ReleaseEvidenceService(run_cli=violation_runner)
    payload = json.loads(
        service.create_evidence(
            context=context,
            waive_missing_artifacts=True,
            dry_run=True,
        )
    )

    drc = _gate(payload, "drc")
    erc = _gate(payload, "erc")
    assert drc["passed"] is False
    assert drc["violations"] == 1
    assert erc["passed"] is False
    assert erc["violations"] == 1
    assert any("DRC failed: 1 violation(s)" in r for r in payload["blocking_reasons"])
    assert any("ERC failed: 1 violation(s)" in r for r in payload["blocking_reasons"])


def test_release_evidence_service_approves_hv_with_dru(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    dru_file = context.project_dir / "isolation.kicad_dru"
    dru_file.write_text('(rule "HV_Clearance" (clearance 3.0mm))', encoding="utf-8")

    service = module.ReleaseEvidenceService(run_cli=_successful_runner)
    payload = json.loads(
        service.create_evidence(
            context=context,
            product_domain="hazardous_mains",
            voltage_v=400.0,
            dry_run=True,
        )
    )

    hv_gate = _gate(payload, "hv_safety")
    assert hv_gate["passed"] is True
    assert "HV design rules found in isolation.kicad_dru." in str(hv_gate.get("detail"))


def test_run_cli_drc_and_erc_handle_unlink_os_error(tmp_path: Path) -> None:
    module = _module()
    pcb = tmp_path / "board.kicad_pcb"
    pcb.touch()
    sch = tmp_path / "board.kicad_sch"
    sch.touch()

    def unlinking_runner(*args: str) -> tuple[int, str, str]:
        Path(args[3]).unlink(missing_ok=True)
        return 0, "", ""

    passed, violations, unconnected, err = module._run_cli_drc(unlinking_runner, pcb)
    assert passed is False
    assert violations == -1
    assert unconnected == -1
    assert err == "DRC exited with code 0"

    erc_passed, erc_violations, erc_err = module._run_cli_erc(unlinking_runner, sch)
    assert erc_passed is False
    assert erc_violations == -1
    assert erc_err == "ERC exited with code 0"


@pytest.mark.parametrize(
    ("kind", "report", "gate"),
    [
        ("sch", {"sheets": [{"path": "/", "violations": [{"severity": "error"}]}]}, "erc"),
        (
            "pcb",
            {
                "violations": [],
                "unconnected_items": [],
                "schematic_parity": [{"severity": "error"}],
            },
            "drc",
        ),
        ("sch", {}, "erc"),
        ("pcb", {"violations": None, "unconnected_items": []}, "drc"),
    ],
)
def test_release_evidence_blocks_findings_or_invalid_report(
    tmp_path: Path, kind: str, report: dict[str, object], gate: str
) -> None:
    module = _module()
    context = _context(tmp_path)

    def runner(*args: str) -> tuple[int, str, str]:
        if args[0] == kind:
            output = Path(args[args.index("--output") + 1])
            output.write_text(json.dumps(report), encoding="utf-8")
            return 0, "", ""
        return _successful_runner(*args)

    service = module.ReleaseEvidenceService(run_cli=runner)
    payload = json.loads(service.create_evidence(context=context, dry_run=True))

    assert payload["verdict"] == "release_blocked"
    assert _gate(payload, gate)["passed"] is False


def test_empty_artifact_cannot_satisfy_release_coverage(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    (context.output_dir / "demo.drl").write_bytes(b"")
    payload = json.loads(_successful_service(module).create_evidence(context=context, dry_run=True))
    assert payload["verdict"] == "release_blocked"
    assert "drill" in _gate(payload, "artifact_coverage")["missing"]


def test_report_bound_artifact_changed_blocks_even_with_waiver(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    artifact = context.output_dir / "demo-F_Cu.gbr"
    report = {
        "schema_version": "manufacturing_release.v1",
        "artifacts": [
            {
                "relative_path": artifact.name,
                "sha256": module.sha256_file(artifact),
                "size_bytes": artifact.stat().st_size,
            }
        ],
    }
    (context.output_dir / "manufacturing_release_report.json").write_text(json.dumps(report))
    artifact.write_text("changed", encoding="utf8")
    payload = json.loads(
        _successful_service(module).create_evidence(
            context=context, dry_run=True, waive_missing_artifacts=True
        )
    )
    assert payload["verdict"] == "release_blocked"
    assert any("report" in reason.lower() for reason in payload["blocking_reasons"])


def test_in_progress_export_cannot_be_approved(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    (context.output_dir / ".manufacturing-package-in-progress").mkdir()
    payload = json.loads(
        _successful_service(module).create_evidence(
            context=context, dry_run=True, waive_missing_artifacts=True
        )
    )
    assert payload["verdict"] == "release_blocked"


def test_valid_report_excludes_unbound_files(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    records = [
        {
            "relative_path": path.name,
            "sha256": module.sha256_file(path),
            "size_bytes": path.stat().st_size,
        }
        for path in sorted(context.output_dir.iterdir())
    ]
    (context.output_dir / "manufacturing_release_report.json").write_text(
        json.dumps({"schema_version": "manufacturing_release.v1", "artifacts": records}),
        encoding="utf8",
    )
    archive = context.output_dir / "archive"
    archive.mkdir()
    (archive / "old.gbr").write_text("old", encoding="utf8")
    payload = json.loads(_successful_service(module).create_evidence(context=context, dry_run=True))
    assert payload["verdict"] == "release_approved"
    assert payload["file_count"] == 4
    assert all("archive" not in item["filename"] for item in payload["files"])


def test_report_artifact_changed_during_validation_blocks(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    records = [
        {
            "relative_path": path.name,
            "sha256": module.sha256_file(path),
            "size_bytes": path.stat().st_size,
        }
        for path in sorted(context.output_dir.iterdir())
    ]
    (context.output_dir / "manufacturing_release_report.json").write_text(
        json.dumps({"schema_version": "manufacturing_release.v1", "artifacts": records}),
        encoding="utf8",
    )

    def runner(*args: str) -> tuple[int, str, str]:
        if args[:2] == ("sch", "erc"):
            (context.output_dir / "demo.drl").write_text("new drill", encoding="utf8")
        return _successful_runner(*args)

    payload = json.loads(
        module.ReleaseEvidenceService(run_cli=runner).create_evidence(context=context, dry_run=True)
    )
    assert payload["verdict"] == "release_blocked"


def test_incomplete_package_cannot_fall_back_to_standalone_files(tmp_path: Path) -> None:
    module = _module()
    context = _context(tmp_path)
    (context.output_dir / module.INCOMPLETE_PACKAGE_MARKER).mkdir()
    payload = json.loads(
        _successful_service(module).create_evidence(
            context=context, dry_run=True, waive_missing_artifacts=True
        )
    )
    assert payload["verdict"] == "release_blocked"
    assert any("incomplete package" in reason for reason in payload["blocking_reasons"])
