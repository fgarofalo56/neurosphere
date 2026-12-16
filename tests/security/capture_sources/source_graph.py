"""Static import graph and call scan of the repo's own packages (PRP-111 item 6; no tests here).

Copied from ``tests/security/interaction_access/_imports.py`` (same-named test packages shadow
each other in one pytest session, so helpers are copied, not imported) and widened to every
first-party top-level package (``neurosphere_*``: the API, the workers, core, contracts, the agent
SDK and the connectors). The graph is built from the AST of the source files, never by importing
them, so a module reached only through a lazy or conditional import still counts. Importing
``a.b.c`` also runs ``a/__init__.py`` and ``a/b/__init__.py``, so each package ``__init__`` on the
way is an edge too.
"""

from __future__ import annotations

import ast
import importlib.util
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Final

REPO_ROOT: Final = Path(__file__).resolve().parents[3]
#: Where first-party production packages live (tests and virtualenvs are skipped).
SOURCE_TREES: Final = ("packages", "services", "connectors")
_SKIPPED_PARTS: Final = frozenset({"tests", ".venv", "node_modules", "__pycache__", "build"})


def _is_first_party(top: str) -> bool:
    return top.startswith("neurosphere_")


@cache
def _root(top: str) -> Path | None:
    """The directory holding the top-level package ``top`` (its ``__init__`` is not executed)."""
    spec = importlib.util.find_spec(top)
    if spec is None or not spec.submodule_search_locations:
        return None
    return Path(next(iter(spec.submodule_search_locations))).resolve().parent


def module_file(name: str) -> Path | None:
    """The source file of first-party module ``name``, else None (third-party or absent)."""
    top = name.split(".", 1)[0]
    if not _is_first_party(top):
        return None
    root = _root(top)
    if root is None:
        return None
    base = root.joinpath(*name.split("."))
    for candidate in (base / "__init__.py", base.with_suffix(".py")):
        if candidate.is_file():
            return candidate
    return None


def _is_package(name: str) -> bool:
    path = module_file(name)
    return path is not None and path.name == "__init__.py"


def _parents(name: str) -> Iterator[str]:
    parts = name.split(".")
    for i in range(1, len(parts)):
        yield ".".join(parts[:i])


@cache
def parse(name: str) -> ast.Module | None:
    path = module_file(name)
    if path is None:
        return None
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _resolve_relative(name: str, level: int, module: str | None) -> str:
    package = name if _is_package(name) else name.rpartition(".")[0]
    parts = package.split(".")
    if level > 1:
        parts = parts[: len(parts) - (level - 1)]
    base = ".".join(parts)
    return f"{base}.{module}" if module else base


def import_froms(name: str) -> Iterator[tuple[str, str]]:
    """``(module, imported name)`` of every ``from module import name`` in ``name`` (resolved)."""
    tree = parse(name)
    if tree is None:
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            target = (
                _resolve_relative(name, node.level, node.module)
                if node.level
                else node.module or ""
            )
            for alias in node.names:
                yield target, alias.name


def imports_of(name: str) -> set[str]:
    """First-party modules ``name`` imports anywhere in its source (top level or nested)."""
    tree = parse(name)
    if tree is None:
        return set()
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.add(alias.name)
    for target, alias in import_froms(name):
        out.add(target)
        # ``from pkg import sub`` imports the submodule when one exists.
        sub = f"{target}.{alias}"
        if module_file(sub) is not None:
            out.add(sub)
    resolved: set[str] = set()
    for target in out:
        if module_file(target) is None:
            continue
        resolved.add(target)
        resolved.update(p for p in _parents(target) if module_file(p) is not None)
    resolved.discard(name)
    return resolved


def package_modules(package: str) -> list[str]:
    """Every module of first-party package ``package`` (from its source tree)."""
    init = module_file(package)
    assert init is not None and init.name == "__init__.py", package
    root = init.parent
    names: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).with_suffix("")
        parts = [p for p in rel.parts if p != "__init__"]
        names.append(".".join([package, *parts]))
    return names


@cache
def first_party_packages() -> tuple[str, ...]:
    """Every top-level ``neurosphere_*`` production package under the source trees."""
    found: set[str] = set()
    for tree in SOURCE_TREES:
        for init in (REPO_ROOT / tree).rglob("neurosphere_*/__init__.py"):
            rel = init.relative_to(REPO_ROOT)
            if _SKIPPED_PARTS.intersection(rel.parts):
                continue
            top = init.parent.name
            if module_file(top) is not None:
                found.add(top)
    return tuple(sorted(found))


@dataclass
class Closure:
    """Every module reachable from the roots, with one import path to each (for messages)."""

    reached: dict[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])

    def path_to(self, name: str) -> str:
        return " -> ".join(self.reached[name])


def is_under(name: str, prefixes: Iterable[str]) -> bool:
    return any(name == p or name.startswith(p + ".") for p in prefixes)


def closure(roots: Iterable[str], *, barriers: Iterable[str] = ()) -> Closure:
    """Breadth-first closure; a module named EXACTLY in ``barriers`` is recorded, not expanded."""
    stop = frozenset(barriers)
    result = Closure()
    queue: list[tuple[str, tuple[str, ...]]] = []
    for root in sorted(set(roots)):
        for start in [*_parents(root), root]:
            if module_file(start) is not None and start not in result.reached:
                result.reached[start] = (start,)
                queue.append((start, (start,)))
    while queue:
        name, path = queue.pop(0)
        if name in stop:
            continue
        for target in sorted(imports_of(name)):
            if target not in result.reached:
                result.reached[target] = (*path, target)
                queue.append((target, (*path, target)))
    return result


# --- call scan ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CallSite:
    """One call: module, the class it is in (or ``""``), the function, the callee text, line."""

    module: str
    owner: str
    function: str
    callee: str
    line: int


def call_sites(name: str) -> Iterator[tuple[ast.Call, CallSite]]:
    """Every call in module ``name`` with the class and function that contain it."""
    tree = parse(name)
    if tree is None:
        return

    def visit(node: ast.AST, owner: str, function: str) -> Iterator[tuple[ast.Call, CallSite]]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                yield from visit(child, child.name, function)
            elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                yield from visit(child, owner, child.name)
            else:
                if isinstance(child, ast.Call):
                    callee = ast.unparse(child.func)
                    yield child, CallSite(name, owner, function, callee, child.lineno)
                yield from visit(child, owner, function)

    yield from visit(tree, "", "")


def receiver_tail(call: ast.Call) -> str | None:
    """For ``a.b.c.put(...)`` the name ``c``; ``None`` when the callee is not an attribute."""
    func = call.func
    if not isinstance(func, ast.Attribute):
        return None
    value = func.value
    if isinstance(value, ast.Attribute):
        return value.attr
    if isinstance(value, ast.Name):
        return value.id
    return None
