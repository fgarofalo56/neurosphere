"""PRP-87 criterion 3: no API builder imports the ``azure`` SDK or names a ``Cosmos*`` class.

Builders obtain stores, clients and credentials through ``ctx.port``. The scan is an AST walk
(imports, names, attributes), so docstrings and comments never count. Our own
``neurosphere_core.search.azure`` is allowed: only the top-level ``azure`` package is forbidden.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import neurosphere_api.runtime as runtime_package

_RUNTIME = Path(runtime_package.__file__).resolve().parent
_BUILDERS = _RUNTIME / "builders"
_COSMOS_NAME = re.compile(r"Cosmos[A-Z]\w*")
#: Only the Azure provider's own builder module defines the shared-client accessors.
_CLIENT_ACCESSORS = frozenset({"cosmos_client", "cosmos_database"})


def _scanned() -> list[Path]:
    return [*sorted(_BUILDERS.glob("*.py")), _RUNTIME / "compose.py"]


def violations(source: str, *, allow_client_accessors: bool = False) -> list[str]:
    """What in ``source`` breaks the rule, as short descriptions (empty when clean)."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend(f"import {a.name}" for a in node.names if a.name.split(".")[0] == "azure")
            found.extend(f"import {a.name}" for a in node.names if _COSMOS_NAME.fullmatch(a.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module and node.module.split(".")[0] == "azure":
                found.append(f"from {node.module} import ...")
            found.extend(f"import {a.name}" for a in node.names if _COSMOS_NAME.fullmatch(a.name))
        elif isinstance(node, ast.Name) and _COSMOS_NAME.fullmatch(node.id):
            found.append(f"name {node.id}")
        elif isinstance(node, ast.Attribute) and _COSMOS_NAME.fullmatch(node.attr):
            found.append(f"attribute {node.attr}")
        elif (
            not allow_client_accessors
            and isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _CLIENT_ACCESSORS
        ):
            found.append(f"call {node.func.attr}()")
    return found


def test_the_scan_covers_every_builder() -> None:
    names = {path.name for path in _scanned()}
    assert {"gateway.py", "governance.py", "interactions.py", "compose.py"} <= names
    assert len(names) > 20


def test_no_builder_imports_azure_or_names_a_cosmos_class() -> None:
    offenders = {
        path.name: found
        for path in _scanned()
        if (
            found := violations(
                path.read_text(encoding="utf-8"),
                allow_client_accessors=path.name == "__init__.py",
            )
        )
    }
    assert not offenders, offenders


def test_the_scanner_flags_a_synthetic_offender() -> None:
    source = (
        "import azure.identity\n"
        "from azure.cosmos import CosmosClient\n"
        "from neurosphere_core.admin import CosmosAdminConfigRepository\n"
        "import neurosphere_core.gateway as gateway\n"
        "def build(ctx):\n"
        "    store = gateway.CosmosGatewayStore.from_client(ctx.cosmos_client())\n"
        "    return isinstance(store, CosmosGatewayStore)\n"
    )
    found = violations(source)
    assert "import azure.identity" in found
    assert "from azure.cosmos import ..." in found
    assert "import CosmosClient" in found
    assert "import CosmosAdminConfigRepository" in found
    assert "attribute CosmosGatewayStore" in found
    assert "name CosmosGatewayStore" in found
    assert "call cosmos_client()" in found
    assert violations("ctx.cosmos_database()", allow_client_accessors=True) == []


def test_the_scanner_allows_our_own_azure_named_modules() -> None:
    source = (
        "from neurosphere_core.search.azure import FallbackAuthorizedSearch\n"
        "from neurosphere_api.runtime.backends.azure import ContainerMissingError\n"
        "azure = state.get_backends().azure\n"
        '"""CosmosGatewayStore in a docstring is fine."""\n'
    )
    assert violations(source) == []
