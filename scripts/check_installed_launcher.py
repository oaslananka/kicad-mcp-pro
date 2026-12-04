"""Exercise a real uv-installed wheel in a disposable tool environment."""

from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404 -- isolated CLI acceptance requires child processes.
import sys
import tempfile
import tomllib
from pathlib import Path

PACKAGE = "kicad-mcp-pro"


def _run(
    executable: Path,
    args: list[str],
    root: Path,
    env: dict[str, str],
    *,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    # Only resolved runner uv and launchers/interpreters created in our disposable
    # tool directory reach this helper. Fixed argv, no shell or user commands.
    if not executable.is_absolute() or not executable.is_file():
        raise RuntimeError("Expected an absolute executable file")
    return subprocess.run(  # nosec B603  # nosemgrep
        [str(executable), *args],
        cwd=root,
        env=env,
        shell=False,
        check=check,
        capture_output=True,
        text=True,
        timeout=300,
    )


def _verify(
    uv: Path, launcher: Path, python: Path, version: str, root: Path, env: dict[str, str]
) -> None:
    result = _run(launcher, ["--version"], root, env)
    if result.stdout.strip() != version or result.stderr:
        raise RuntimeError(f"Unexpected launcher version output: {result.stdout} {result.stderr}")
    _run(launcher, ["--help"], root, env)
    _run(python, ["-c", "from cryptography.exceptions import InvalidTag; import mcp"], root, env)
    _run(uv, ["pip", "check", "--python", str(python)], root, env)


def main() -> None:
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = project["version"]
    (wheel,) = Path("dist").resolve().glob(f"kicad_mcp_pro-{version}-*.whl")
    uv_path = shutil.which("uv")
    if uv_path is None:
        raise RuntimeError("uv is required for installed launcher acceptance")
    uv = Path(uv_path).resolve()
    with tempfile.TemporaryDirectory(prefix="kicad tool smoke ") as directory:
        root = Path(directory).resolve()
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT"):
            env.pop(key, None)
        env.update(UV_TOOL_DIR=str(root / "tools"), UV_TOOL_BIN_DIR=str(root / "bin"))
        install = ["tool", "install", "--python", sys.executable, str(wheel)]
        _run(uv, install, root, env)
        windows = os.name == "nt"
        launcher = root / "bin" / ("kicad-mcp-pro.exe" if windows else PACKAGE)
        tool_dir = root / "tools" / PACKAGE
        python = tool_dir / ("Scripts/python.exe" if windows else "bin/python")
        _verify(uv, launcher, python, version, root, env)

        # Exercise the observed field upgrade from the last broken installation.
        # Pin the regression baseline instead of selecting an unreviewed latest release.
        previous = "4.23.0"
        _run(
            uv,
            ["tool", "install", "--force", "--python", sys.executable, f"{PACKAGE}=={previous}"],
            root,
            env,
        )
        _verify(uv, launcher, python, previous, root, env)
        _run(uv, [*install, "--force"], root, env)
        _verify(uv, launcher, python, version, root, env)

        # Remove only a directory entry from this disposable environment, not shared cache bytes.
        module = _run(
            python,
            ["-c", "import cryptography.exceptions as m; print(m.__file__)"],
            root,
            env,
        )
        missing = Path(module.stdout.strip())
        if not missing.resolve().is_relative_to(tool_dir.resolve()):
            raise RuntimeError("Refusing to alter files outside the isolated tool environment")
        missing.unlink()
        result = _run(launcher, ["--version"], root, env)
        if result.stdout.strip() != version or result.stderr:
            raise RuntimeError("Version command failed in the damaged tool environment")
        failed = _run(launcher, ["doctor"], root, env, check=False)
        if (
            failed.returncode == 0
            or failed.stdout
            or "cryptography.exceptions" not in failed.stderr
            or "uv tool upgrade --reinstall --no-cache" not in failed.stderr
        ):
            raise RuntimeError(f"Unexpected damaged-runtime diagnostics: {failed}")
        _run(uv, [*install, "--reinstall"], root, env)
        _verify(uv, launcher, python, version, root, env)
    print("INSTALLED_LAUNCHER_REPAIR=PASS")


if __name__ == "__main__":
    main()
