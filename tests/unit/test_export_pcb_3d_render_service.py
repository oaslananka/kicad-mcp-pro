from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol

import pytest


def _service_module() -> ModuleType:
    spec = importlib.util.find_spec("kicad_mcp.export.pcb_3d_render")
    assert spec is not None, "PCB 3D render service module must be extracted"
    return importlib.import_module("kicad_mcp.export.pcb_3d_render")


def _service_type() -> type[Any]:
    return _service_module().ExportPcb3dRenderService


class RenderService(Protocol):
    def render(self, options: object) -> object: ...


def _render(service: RenderService, **overrides: object) -> object:
    options = _service_module().Pcb3dRenderOptions(**overrides)
    return service.render(options)


def _service(
    tmp_path: Path,
    *,
    supported: bool = True,
    variant_args: list[str] | None = None,
    cli_result: tuple[int, str, str] = (0, "", ""),
    image_bytes: bytes | None = None,
):
    service_type = _service_type()
    calls: dict[str, list[Any]] = {
        "pcb": [],
        "supported": [],
        "resolve": [],
        "variant": [],
        "cli": [],
        "human_size": [],
    }

    def get_pcb_file() -> Path:
        calls["pcb"].append(None)
        return tmp_path / "demo.kicad_pcb"

    def is_supported() -> bool:
        calls["supported"].append(None)
        return supported

    def resolve_output_file(subdir: str, output_file: str, *, default_name: str) -> Path:
        calls["resolve"].append((subdir, output_file, default_name))
        if output_file == "bad.png":
            raise ValueError("unsafe output")
        path = tmp_path / "output" / subdir / (output_file or default_name)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def active_variant_args() -> list[str]:
        calls["variant"].append(None)
        return list(variant_args or [])

    def run_cli_variants(variants: list[list[str]]) -> tuple[int, str, str]:
        calls["cli"].append(variants)
        if image_bytes is not None:
            argv = variants[0]
            Path(argv[argv.index("--output") + 1]).write_bytes(image_bytes)
        return cli_result

    def human_size(size: int) -> str:
        calls["human_size"].append(size)
        return f"size:{size}"

    service = service_type(
        get_pcb_file=get_pcb_file,
        is_supported=is_supported,
        resolve_output_file=resolve_output_file,
        active_variant_args=active_variant_args,
        run_cli_variants=run_cli_variants,
        human_size=human_size,
    )
    return service, calls


def test_render_preserves_default_argv_and_active_variant_order(tmp_path: Path) -> None:
    service, calls = _service(tmp_path, variant_args=["--variant", "assembly-a"])

    response = _render(service)

    out_file = tmp_path / "output" / "3d" / "render.png"
    assert calls["pcb"] == [None]
    assert calls["supported"] == [None]
    assert calls["resolve"] == [("3d", "render.png", "render.png")]
    assert calls["variant"] == [None]
    staged = Path(calls["cli"][0][0][3])
    assert staged.name == out_file.name
    assert staged.parent.parent == out_file.parent
    assert not staged.parent.exists()
    assert calls["cli"] == [
        [
            [
                "pcb",
                "render",
                "--output",
                str(staged),
                "--side",
                "top",
                "--zoom",
                "1.0",
                "--floor",
                "--perspective",
                "--variant",
                "assembly-a",
                str(tmp_path / "demo.kicad_pcb"),
            ]
        ]
    ]
    assert response.text == "3D render failed: CLI produced no fresh nonempty image."
    assert response.image_path is None
    assert response.summary is None


def test_render_preserves_all_optional_flags_and_order(tmp_path: Path) -> None:
    service, calls = _service(tmp_path)

    _render(
        service,
        output_file="custom.jpg",
        side="bottom",
        zoom=2.5,
        width=1920,
        height=1080,
        quality=0.75,
        preset="photo",
        use_board_stackup_colors=True,
        floor=False,
        perspective=False,
        pan_x=1.25,
        pan_y=-2.5,
        rotate_x=10.0,
        rotate_y=20.0,
        rotate_z=30.0,
        light_top=0.1,
        light_bottom=0.2,
        light_side=0.3,
        light_camera=0.4,
        light_side_elevation=45.0,
    )

    out_file = tmp_path / "output" / "3d" / "custom.jpg"
    staged = Path(calls["cli"][0][0][3])
    assert staged.name == out_file.name
    assert staged.parent.parent == out_file.parent
    assert not staged.parent.exists()
    assert calls["cli"] == [
        [
            [
                "pcb",
                "render",
                "--output",
                str(staged),
                "--side",
                "bottom",
                "--zoom",
                "2.5",
                "--width",
                "1920",
                "--height",
                "1080",
                "--quality",
                "0.75",
                "--preset",
                "photo",
                "--use-board-stackup-colors",
                "--pan",
                "1.25,-2.5",
                "--rotate",
                "10.0,20.0,30.0",
                "--light-top",
                "0.1",
                "--light-bottom",
                "0.2",
                "--light-side",
                "0.3",
                "--light-camera",
                "0.4",
                "--light-side-elevation",
                "45.0",
                str(tmp_path / "demo.kicad_pcb"),
            ]
        ]
    ]


def test_render_preserves_partial_pan_and_rotation_defaults(tmp_path: Path) -> None:
    service, calls = _service(tmp_path)

    _render(service, pan_y=3.0, rotate_y=12.0)

    args = calls["cli"][0][0]
    assert args[args.index("--pan") + 1] == "0.0,3.0"
    assert args[args.index("--rotate") + 1] == "0,12.0,0"


def test_render_preserves_capability_and_path_failures(tmp_path: Path) -> None:
    unsupported, unsupported_calls = _service(tmp_path, supported=False)
    response = _render(unsupported)
    assert response.text == "3D render export is not supported by the detected KiCad CLI."
    assert unsupported_calls["pcb"] == [None]
    assert unsupported_calls["resolve"] == []
    assert unsupported_calls["cli"] == []

    invalid, invalid_calls = _service(tmp_path)
    response = _render(invalid, output_file="bad.png")
    assert response.text == "Invalid output path: unsafe output"
    assert invalid_calls["cli"] == []


@pytest.mark.parametrize(
    ("floor", "perspective"),
    [(True, True), (True, False), (False, True), (False, False)],
)
def test_render_uses_native_positive_switches(
    tmp_path: Path, floor: bool, perspective: bool
) -> None:
    service, calls = _service(tmp_path)
    _render(service, floor=floor, perspective=perspective)
    argv = calls["cli"][0][0]
    assert ("--floor" in argv) is floor
    assert ("--perspective" in argv) is perspective
    assert "--no-floor" not in argv
    assert "--orthographic" not in argv


@pytest.mark.parametrize(
    ("stdout", "stderr", "expected"),
    [
        ("stdout detail", "stderr detail", "stderr detail"),
        ("Unknown argument: --example\nUsage: pcb render", "", "Unknown argument: --example"),
        ("stdout detail", "  ", "stdout detail"),
        ("", "", "No diagnostic output; check KiCad CLI render options and project."),
    ],
)
def test_render_failure_preserves_exit_code_and_useful_diagnostic(
    tmp_path: Path, stdout: str, stderr: str, expected: str
) -> None:
    service, _ = _service(tmp_path, cli_result=(2, stdout, stderr))
    assert _render(service).text == f"3D render failed: exit code 2; {expected}"


def test_render_failure_diagnostic_is_bounded(tmp_path: Path) -> None:
    service, _ = _service(tmp_path, cli_result=(1, "x" * 10000, ""))
    text = _render(service).text
    assert text.startswith("3D render failed: exit code 1; xxx")
    assert len(text) < 600


def test_render_returns_image_response_with_human_size_when_artifact_exists(tmp_path: Path) -> None:
    service, calls = _service(tmp_path, image_bytes=b"png-bytes")
    out_file = tmp_path / "output" / "3d" / "board.png"
    out_file.parent.mkdir(parents=True)
    out_file.write_bytes(b"old image")

    response = _render(service, output_file="board.png")

    assert response.text is None
    assert response.image_path == out_file
    assert out_file.read_bytes() == b"png-bytes"
    assert response.summary == f"Rendered board image exported to {out_file} (size:9)"
    assert calls["human_size"] == [9]


def test_render_zero_exit_without_artifact_is_not_success(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    response = _render(service)
    assert response.image_path is None
    assert response.text.startswith("3D render failed:")


def test_render_does_not_return_stale_image_after_zero_exit(tmp_path: Path) -> None:
    service, _ = _service(tmp_path)
    old = tmp_path / "output" / "3d" / "render.png"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"previous render")
    response = _render(service)
    assert response.image_path is None
    assert response.text.startswith("3D render failed:")
    assert old.read_bytes() == b"previous render"


def test_render_empty_artifact_preserves_existing_image(tmp_path: Path) -> None:
    service, _ = _service(tmp_path, image_bytes=b"")
    old = tmp_path / "output" / "3d" / "render.png"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"previous render")
    response = _render(service)
    assert response.image_path is None
    assert response.text.startswith("3D render failed:")
    assert old.read_bytes() == b"previous render"


def test_render_failed_cli_does_not_publish_partial_artifact(tmp_path: Path) -> None:
    service, calls = _service(tmp_path, cli_result=(2, "", "error"), image_bytes=b"partial")
    response = _render(service)
    assert response.text == "3D render failed: exit code 2; error"
    assert not (tmp_path / "output" / "3d" / "render.png").exists()
    assert not Path(calls["cli"][0][0][3]).parent.exists()


def test_render_refuses_redirected_output(tmp_path: Path) -> None:
    service, calls = _service(tmp_path)
    target = tmp_path / "output" / "3d" / "render.png"
    target.parent.mkdir(parents=True)
    original = tmp_path / "existing.png"
    original.write_bytes(b"preserve")
    try:
        target.symlink_to(original)
    except (OSError, NotImplementedError):
        pytest.skip("Symlinks are unavailable")
    response = _render(service)
    assert response.text == "3D render failed: redirected output file."
    assert calls["cli"] == []
    assert original.read_bytes() == b"preserve"


def test_render_publication_failure_preserves_existing_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service, calls = _service(tmp_path, image_bytes=b"new render")
    old = tmp_path / "output" / "3d" / "render.png"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"previous render")

    def fail_replace(_path: Path, _target: Path) -> None:
        raise OSError("locked")

    monkeypatch.setattr(Path, "replace", fail_replace)
    response = _render(service)
    assert response.text == "3D render failed: could not publish image artifact."
    assert old.read_bytes() == b"previous render"
    assert not Path(calls["cli"][0][0][3]).parent.exists()
