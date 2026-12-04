"""Exercise a real uv-installed wheel in a disposable tool environment."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

PACKAGE = "kicad-mcp-pro"


def _run(args: list[str], root: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, cwd=root, env=env, check=True, capture_output=True, text=True, timeout=300
    )


def _verify(launcher: Path, python: Path, version: str, root: Path, env: dict[str, str]) -> None:
    result = _run([str(launcher), "--version"], root, env)
    if result.stdout.strip() != version or result.stderr:
        raise RuntimeError(f"Unexpected launcher version output: {result.stdout} {result.stderr}")
    _run([str(launcher), "--help"], root, env)
    _run(
        [str(python), "-c", "from cryptography.exceptions import InvalidTag; import mcp"], root, env
    )
    _run(["uv", "pip", "check", "--python", str(python)], root, env)


def main() -> None:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = project["version"]
    (wheel,) = Path("dist").resolve().glob(f"kicad_mcp_pro-{version}-*.whl")
    with tempfile.TemporaryDirectory(prefix="kicad tool smoke ") as directory:
        root = Path(directory)
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
            env.pop(key, None)
        env.update(UV_TOOL_DIR=str(root / "tools"), UV_TOOL_BIN_DIR=str(root / "bin"))
        install = ["uv", "tool", "install", "--python", sys.executable, str(wheel)]
        _run(install, root, env)
        windows = os.name == "nt"
        launcher = root / "bin" / ("kicad-mcp-pro.exe" if windows else PACKAGE)
        tool_dir = root / "tools" / PACKAGE
        python = tool_dir / ("Scripts/python.exe" if windows else "bin/python")
        _verify(launcher, python, version, root, env)

        # Remove only a directory entry from this disposable environment, not shared cache bytes.
        module = _run(
            [str(python), "-c", "import cryptography.exceptions as m; print(m.__file__)"],
            root,
            env,
        )
        missing = Path(module.stdout.strip())
        if not missing.resolve().is_relative_to(tool_dir.resolve()):
            raise RuntimeError("Refusing to alter files outside the isolated tool environment")
        missing.unlink()
        result = _run([str(launcher), "--version"], root, env)
        if result.stdout.strip() != version or result.stderr:
            raise RuntimeError("Version command failed in the damaged tool environment")
        failed = subprocess.run(
            [str(launcher), "doctor"],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        if (
            failed.returncode == 0
            or failed.stdout
            or "cryptography.exceptions" not in failed.stderr
            or "uv tool upgrade --reinstall --no-cache" not in failed.stderr
        ):
            raise RuntimeError(f"Unexpected damaged-runtime diagnostics: {failed}")
        _run([*install, "--reinstall"], root, env)
        _verify(launcher, python, version, root, env)
    print("INSTALLED_LAUNCHER_REPAIR=PASS")


if __name__ == "__main__":
    main()
