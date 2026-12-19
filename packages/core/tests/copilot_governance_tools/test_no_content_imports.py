"""PRP-116 criterion 4 (static half): the governance tool modules have no path to content.

Neither the modules themselves nor anything they import at load time names the decrypting
reader, ``read_content``, ``open_envelope`` or a key wrapper, or imports the crypto package, the
interaction store or the API interaction explorer.
"""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Final

GOVERNANCE_MODULES: Final = (
    "neurosphere_core.copilot.tools.governance_ports",
    "neurosphere_core.copilot.tools.governance_models",
    "neurosphere_core.copilot.tools.governance_tools",
    "neurosphere_core.copilot.tools.governance_drafts",
)
FORBIDDEN_NAMES: Final = frozenset(
    {"InteractionContentReader", "read_content", "open_envelope", "read_many", "decrypt_stored"}
)
FORBIDDEN_IMPORTS: Final = (
    "neurosphere_core.crypto",
    "neurosphere_core.interactions",
    "neurosphere_api",
)


def _tree(module: str) -> ast.Module:
    spec = importlib.util.find_spec(module)
    assert spec is not None and spec.origin is not None
    return ast.parse(Path(spec.origin).read_text(encoding="utf-8"))


def _names(tree: ast.Module) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.alias):
            found.add(node.name.rsplit(".", 1)[-1])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
    return found


def _imports(tree: ast.Module) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
    return out


def test_modules_name_no_content_reader_or_key_wrapper() -> None:
    for module in GOVERNANCE_MODULES:
        names = _names(_tree(module))
        assert not (names & FORBIDDEN_NAMES), module
        assert not [n for n in names if n.endswith("KeyWrapper")], module


def test_modules_import_no_crypto_store_or_explorer() -> None:
    for module in GOVERNANCE_MODULES:
        for imported in _imports(_tree(module)):
            assert not imported.startswith(FORBIDDEN_IMPORTS), (module, imported)


def test_loading_the_tools_loads_no_content_module() -> None:
    """Transitive: a fresh interpreter that imports the tools has loaded none of them."""
    code = (
        "import sys\n"
        "import neurosphere_core.copilot.tools.governance_tools\n"
        "import neurosphere_core.copilot.tools.governance_drafts\n"
        f"bad = sorted(m for m in sys.modules if m.startswith({FORBIDDEN_IMPORTS!r}))\n"
        "print(','.join(bad))\n"
    )
    out = subprocess.run(  # noqa: S603 - fixed code, this interpreter
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=120
    )
    assert out.stdout.strip() == ""
