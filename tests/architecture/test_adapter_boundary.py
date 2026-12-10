"""Adapter import boundary with a deletion-only ratchet (PRP-85 item 5)."""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType


def _load_boundary() -> ModuleType:
    # Loaded by path under a unique name: test dirs here have no __init__.py, so a
    # bare ``import boundary`` could clash with another module of that name.
    name = "ns_architecture_adapter_boundary"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("boundary.py"))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


b = _load_boundary()


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# --- real tree -------------------------------------------------------------------


def test_no_new_leaks_outside_adapter_paths() -> None:
    leaks = b.scan_leaks()
    new = {p: m for p, m in leaks.items() if p not in b.KNOWN_LEAKS}
    assert not new, (
        "vendor import outside an adapter path (move it into an adapter):\n"
        + "\n".join(f"  {p}: {', '.join(m)}" for p, m in sorted(new.items()))
    )


def test_known_leaks_are_still_leaks() -> None:
    leaks = b.scan_leaks()
    stale = sorted(p for p in b.KNOWN_LEAKS if p not in leaks)
    assert not stale, (
        "KNOWN_LEAKS entries no longer leak or no longer exist; remove them (the list only "
        "shrinks) and lower LEAK_CEILING:\n" + "\n".join(f"  {p}" for p in stale)
    )


def test_leak_ceiling_never_grows() -> None:
    assert len(b.KNOWN_LEAKS) <= b.LEAK_CEILING


def test_known_leak_owners_are_named() -> None:
    bad = {
        p: v
        for p, v in b.KNOWN_LEAKS.items()
        if not (re.fullmatch(r"PRP-\d+", v) or v.startswith("D-11"))
    }
    assert not bad, bad


def test_platform_package_is_vendor_free() -> None:
    # platform/ may not exist yet; platform/azure/** is the adapter and is exempt.
    assert b.scan_platform_package() == {}


# --- fixture tree ----------------------------------------------------------------


def test_fixture_top_level_leak_is_caught(tmp_path: Path) -> None:
    _write(tmp_path, "pkg/mod.py", "import azure.cosmos\n")
    assert b.scan_leaks(["pkg"], tmp_path) == {"pkg/mod.py": ["azure.cosmos"]}


def test_fixture_lazy_and_type_checking_leaks_are_caught(tmp_path: Path) -> None:
    _write(tmp_path, "pkg/lazy.py", "def f():\n    from boto3 import client\n    return client\n")
    _write(
        tmp_path,
        "pkg/typing_only.py",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import asyncpg\n",
    )
    assert set(b.scan_leaks(["pkg"], tmp_path)) == {"pkg/lazy.py", "pkg/typing_only.py"}


def test_fixture_adapter_path_is_not_flagged(tmp_path: Path) -> None:
    _write(tmp_path, "pkg/thing_cosmos.py", "import azure.cosmos\n")
    _write(tmp_path, "pkg/publisher_eventhubs.py", "import azure.eventhub\n")
    assert b.scan_leaks(["pkg"], tmp_path) == {}


def test_fixture_test_code_is_not_flagged(tmp_path: Path) -> None:
    _write(tmp_path, "pkg/sub/tests/helper.py", "import azure.cosmos\n")
    _write(tmp_path, "pkg/test_x.py", "import azure.cosmos\n")
    _write(tmp_path, "pkg/x_test.py", "import azure.cosmos\n")
    _write(tmp_path, "pkg/conftest.py", "import azure.cosmos\n")
    assert b.scan_leaks(["pkg"], tmp_path) == {}


def test_fixture_protobuf_and_relative_imports_are_not_flagged(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "pkg/ok.py",
        "from google.protobuf import message\nfrom . import azure\nimport azurelike\n",
    )
    assert b.scan_leaks(["pkg"], tmp_path) == {}


def test_fixture_google_cloud_is_flagged(tmp_path: Path) -> None:
    _write(tmp_path, "pkg/gcp.py", "from google.cloud import storage\n")
    assert b.scan_leaks(["pkg"], tmp_path) == {"pkg/gcp.py": ["google.cloud"]}


def test_fixture_from_parent_import_child_is_flagged(tmp_path: Path) -> None:
    _write(tmp_path, "pkg/gcp.py", "from google import cloud, protobuf\n")
    assert b.scan_leaks(["pkg"], tmp_path) == {"pkg/gcp.py": ["google.cloud"]}


def test_leak_ceiling_is_a_literal() -> None:
    # A computed ceiling (e.g. len(KNOWN_LEAKS)) makes the never-grows check vacuous.
    tree = ast.parse(Path(__file__).with_name("boundary.py").read_text(encoding="utf-8"))
    values = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.AnnAssign | ast.Assign)
        and any(
            isinstance(t, ast.Name) and t.id == "LEAK_CEILING"
            for t in (node.targets if isinstance(node, ast.Assign) else [node.target])
        )
    ]
    assert len(values) == 1
    assert isinstance(values[0], ast.Constant) and isinstance(values[0].value, int)
