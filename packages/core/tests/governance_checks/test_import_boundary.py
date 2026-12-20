"""PRP-129 criterion 4 (pure part): the check engine imports no executor, catalog service,
platform-control handler or HITL symbol, so it cannot approve, activate or waive anything."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import neurosphere_core.governance.checks as checks

PACKAGE = Path(checks.__file__).resolve().parent
FORBIDDEN = (
    "neurosphere_core.actions",
    "neurosphere_core.hitl",
    "neurosphere_core.catalog",
    "neurosphere_core.platform_control",
    "neurosphere_core.risk",
    "neurosphere_core.governance.policy",
    "neurosphere_api",
)


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_no_module_imports_a_writer() -> None:
    for path in sorted(PACKAGE.glob("*.py")):
        for name in _imports(path):
            assert not name.startswith(FORBIDDEN), f"{path.name} imports {name}"


def test_importing_the_package_loads_no_writer() -> None:
    code = (
        "import sys, neurosphere_core.governance.checks;"
        "bad=[m for m in sys.modules if m.startswith(("
        "'neurosphere_core.actions','neurosphere_core.hitl','neurosphere_core.catalog.approval',"
        "'neurosphere_core.platform_control','neurosphere_api'))];"
        "print(','.join(sorted(bad)))"
    )
    out = subprocess.run(  # noqa: S603 - fixed interpreter and code
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == ""
