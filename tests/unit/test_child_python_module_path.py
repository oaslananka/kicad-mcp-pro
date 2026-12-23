"""Child Python processes must never import kicad_mcp from the current directory."""

import ast
from pathlib import Path

import kicad_mcp

_SOURCE = Path(kicad_mcp.__file__).resolve().parent


def _module_launches(tree: ast.AST):
    """Yield (line, is_safe) for every literal ``-m kicad_mcp...`` argument run."""
    for node in ast.walk(tree):
        if isinstance(node, ast.List | ast.Tuple):
            items = node.elts
        elif isinstance(node, ast.Call):
            items = node.args
        else:
            continue
        values = [item.value if isinstance(item, ast.Constant) else None for item in items]
        for index, value in enumerate(values[:-1]):
            module = values[index + 1]
            if value == "-m" and isinstance(module, str) and module.startswith("kicad_mcp"):
                yield node.lineno, index > 0 and values[index - 1] == "-P"


def test_every_child_module_launch_disables_the_current_directory() -> None:
    launches = [
        (f"{path.relative_to(_SOURCE).as_posix()}:{line}", safe)
        for path in sorted(_SOURCE.rglob("*.py"))
        # The maintainer benchmark harness only runs on repository-owned fixtures.
        if path.relative_to(_SOURCE).parts[0] != "evals"
        for line, safe in _module_launches(ast.parse(path.read_text(encoding="utf-8")))
    ]

    assert launches, "the scan no longer finds any child launch"
    assert [where for where, safe in launches if not safe] == []
