"""PRP-88 item 6c: the vendor-neutral worker modules import no Azure SDK or Azure-named module.

An AST check, independent of ``tests/architecture``: it reads source text only (nothing is
imported), so a module that fails to import for another reason is still checked. An import counts
when its module path has a segment that is ``azure``/starts with ``azure_``/contains ``cosmos`` or
``eventhubs``, or names ``backends_azure``, at any nesting level (function-local imports too)
except inside an ``if TYPE_CHECKING:`` block (annotation-only names).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "neurosphere_workers"
#: ``lifecycle/archive_backend.py`` lives in the core package (the worker lifecycle role uses it).
CORE_PACKAGE = Path(__file__).resolve().parents[4] / "packages" / "core" / "neurosphere_core"
CORE_MODULES = ("lifecycle/archive_backend.py",)

#: Globs (relative to the package) of the modules that must stay vendor-free.
CHECKED_GLOBS = (
    "ingestion/consumer.py",
    "archive/**/*.py",
    "quarantine/**/*.py",
    "runtime/archive_reader.py",
    "projections/outbox/stores*.py",
    "runtime/checkpoint*.py",
    "publication/records*.py",
    "runtime/factories.py",
    "runtime/identity.py",
    "runtime/search_wiring.py",
    "runtime/backends.py",
    "ingestion/wiring.py",
    "admin_platform/prices.py",
)

#: Named Azure adapter modules that may build Azure clients. Each entry carries its reason.
NAMED_EXCEPTIONS: dict[str, str] = {
    # The Azure blob container clients live here; callers reach them through the object_store
    # port in create_archive_sink/create_quarantine_container's callers, but these two
    # construction functions keep their public signatures (clarification 14) and are the
    # blob adapter of the archive and quarantine sinks.
    "archive/factory.py": "create_archive_sink builds the blob container client (public signature)",
    "quarantine/blob.py": "create_quarantine_container builds the blob container client",
}

_AZURE_SEGMENT = re.compile(r"azure|cosmos|eventhubs")


def _is_azure_module(module: str) -> bool:
    return any(_AZURE_SEGMENT.search(segment) for segment in module.split("."))


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def azure_imports(source: str) -> list[tuple[int, str]]:
    """``(line, module)`` of each Azure import outside ``if TYPE_CHECKING:``."""
    found: list[tuple[int, str]] = []

    def walk(nodes: list[ast.stmt]) -> None:
        for node in nodes:
            if isinstance(node, ast.If) and _is_type_checking(node.test):
                walk(node.orelse)
                continue
            if isinstance(node, ast.Import):
                found.extend((node.lineno, a.name) for a in node.names if _is_azure_module(a.name))
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                if _is_azure_module(node.module):
                    found.append((node.lineno, node.module))
                found.extend(
                    (node.lineno, f"{node.module}.{a.name}")
                    for a in node.names
                    if a.name in ("backends_azure", "azure")
                )
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.stmt):
                    walk([child])

    walk(ast.parse(source).body)
    return found


def _checked_files() -> list[Path]:
    files: set[Path] = set()
    for pattern in CHECKED_GLOBS:
        files.update(PACKAGE.glob(pattern))
    files.update(CORE_PACKAGE / name for name in CORE_MODULES)
    return sorted(
        path
        for path in files
        if "cosmos" not in path.name
        and path.name != "backends_azure.py"
        and path.relative_to(PACKAGE.parent if PACKAGE in path.parents else CORE_PACKAGE.parent)
        .as_posix()
        .removeprefix("neurosphere_workers/")
        not in NAMED_EXCEPTIONS
    )


def test_every_glob_matches_a_module() -> None:
    for pattern in CHECKED_GLOBS:
        assert list(PACKAGE.glob(pattern)), pattern
    for name in NAMED_EXCEPTIONS:
        assert (PACKAGE / name).is_file(), name
    for name in CORE_MODULES:
        assert (CORE_PACKAGE / name).is_file(), name


def _label(path: Path) -> str:
    root = PACKAGE if PACKAGE in path.parents else CORE_PACKAGE
    return path.relative_to(root).as_posix()


@pytest.mark.parametrize("path", _checked_files(), ids=_label)
def test_module_imports_no_azure(path: Path) -> None:
    found = azure_imports(path.read_text(encoding="utf-8"))
    assert found == [], f"{_label(path)} imports an Azure module: {found}"


def test_checker_flags_a_synthetic_azure_import() -> None:
    source = (
        "from __future__ import annotations\n"
        "from typing import TYPE_CHECKING\n"
        "import azure.identity\n"
        "from neurosphere_core.catalog.repo.cosmos import X\n"
        "from neurosphere_workers.runtime import backends_azure\n"
        "if TYPE_CHECKING:\n"
        "    from azure.cosmos.aio import CosmosClient\n"
        "def f():\n"
        "    from neurosphere_connector_azure_billing import Y\n"
    )
    modules = [module for _line, module in azure_imports(source)]
    assert "azure.identity" in modules
    assert "neurosphere_workers.runtime.backends_azure" in modules
    assert "neurosphere_core.catalog.repo.cosmos" in modules
    assert "neurosphere_connector_azure_billing" in modules
    assert "azure.cosmos.aio" not in modules


def test_checker_flags_backends_azure_from_import_name() -> None:
    source = "from neurosphere_workers.runtime.backends_azure import register\n"
    assert azure_imports(source) == [(1, "neurosphere_workers.runtime.backends_azure")]
    assert azure_imports("from neurosphere_core.platform import azure\n") == [
        (1, "neurosphere_core.platform.azure")
    ]


def test_checker_passes_a_clean_module() -> None:
    assert azure_imports("import os\nfrom neurosphere_core.cloud import Settings\n") == []
