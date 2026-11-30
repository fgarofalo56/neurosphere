"""Narrow AST inventory of governed writers, excluding storage/seed implementation paths.

Catalog ordinary writes are covered by the HTTP forgery regression. Projection and
publication writes target Policy/Grant, not AgentVersion approval. Low-level stores
and lifecycle ports intentionally remain callable by seeds and executed handlers.
"""

import ast

from .pc_security_support import ROOT

METHODS = {"update_entity", "set_mode", "apply_capture_policy_change"}
EXPECTED = {
    "packages/core/neurosphere_core/actions/platform_control/agent_version.py",
    "packages/core/neurosphere_core/actions/platform_control/capture.py",
    "packages/core/neurosphere_core/actions/platform_control/mode_change.py",
    "packages/core/neurosphere_core/actions/platform_control/policy_publish.py",
    "packages/core/neurosphere_core/governance/policy/projection.py",
    "packages/core/neurosphere_core/search/write_hook.py",
    "services/api/neurosphere_api/catalog/service.py",
    "services/workers/neurosphere_workers/publication/recorder.py",
}


def test_enumerated_governed_writer_calls_have_no_new_route_or_worker_bypass():
    found = set()
    for relative in (
        "packages/core/neurosphere_core",
        "services/api/neurosphere_api",
        "services/workers/neurosphere_workers",
    ):
        for path in (ROOT / relative).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = (
                    node.func.attr
                    if isinstance(node.func, ast.Attribute)
                    else (node.func.id if isinstance(node.func, ast.Name) else "")
                )
                if name in METHODS:
                    found.add(path.relative_to(ROOT).as_posix())
                if name == "publish" and isinstance(node.func, ast.Attribute):
                    receiver = ast.unparse(node.func.value)
                    if "lifecycle" in receiver:
                        relative_path = path.relative_to(ROOT).as_posix()
                        if (
                            relative_path
                            == "services/api/neurosphere_api/runtime/builders/governance.py"
                        ):
                            owner = next(
                                function
                                for function in ast.walk(tree)
                                if isinstance(function, ast.AsyncFunctionDef)
                                and node in list(ast.walk(function))
                            )
                            assert owner.name == "seed_policies"
                            assert "seed=True" in ast.unparse(node)
                        else:
                            assert relative_path == (
                                "packages/core/neurosphere_core/actions/platform_control/policy_publish.py"
                            )
    assert found == EXPECTED
