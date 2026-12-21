"""Narrow AST inventory of governed writers, excluding storage/seed implementation paths.

Catalog ordinary writes are covered by the HTTP forgery regression. Projection and
publication writes target Policy/Grant, not AgentVersion approval. Low-level stores
and lifecycle ports intentionally remain callable by seeds and executed handlers.
"""

import ast
from unittest.mock import AsyncMock, MagicMock

import pytest
from neurosphere_core.errors import ForbiddenError
from neurosphere_workers.connector_runner.sink_entity import RunnerEntityFieldSink
from neurosphere_workers.connector_runner.sink_inventory import RunnerInventorySink
from neurosphere_workers.connector_runner.tenancy import TenancyGuard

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
    "services/workers/neurosphere_workers/connector_runner/sink_entity.py",
    "services/workers/neurosphere_workers/publication/recorder.py",
    # PRP-130 owner stamp: only an attested `still_owned` owner_recertification, only on an
    # active `owner` entity in the obligation's domain, only recertified_at/recertify_by/
    # updated_at, ETag-conditional. Never an agent or AgentVersion.
    "services/workers/neurosphere_workers/attestation/stamp.py",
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


async def test_connector_runner_writer_cannot_touch_agent_version_approval():
    """The runner's sinks refuse AgentVersion/approval writes before any store or audit call."""
    approved = {"state": "approved", "policy_id": None, "policy_version": None}
    domain = "commercial:acme:neurosphere:domain:d1"
    guard = TenancyGuard.of(
        customer_id="acme", cloud="commercial", connector_id="cfg-a", domain_ids=[domain]
    )
    repo, scopes, auditor, handle = AsyncMock(), AsyncMock(), AsyncMock(), MagicMock()
    inventory = RunnerInventorySink(
        repository=repo,
        scopes=scopes,
        guard=guard,
        handle=handle,
        auditor=auditor,
        connector_kind="cursor",
        domain_id=domain,
        clock=MagicMock(),
    )
    fields = RunnerEntityFieldSink(
        repository=repo,
        scopes=scopes,
        guard=guard,
        handle=handle,
        auditor=auditor,
        clock=MagicMock(),
    )
    version_id = "commercial:acme:cursor:agent_version:v1"
    # create: an approved agent version, then approval on an allowed type (direct and nested)
    with pytest.raises(ForbiddenError):
        await inventory.create(
            entity_kind="agent_version",
            natural_key="v1",
            attributes={"agent_id": "x", "version_label": "1", "approval": approved},
        )
    with pytest.raises(ForbiddenError):
        await inventory.create(
            entity_kind="agent", natural_key="a", attributes={"approval": approved}
        )
    with pytest.raises(ForbiddenError):
        await inventory.create(
            entity_kind="agent", natural_key="a", attributes={"note": {"approval": approved}}
        )
    # update: the field itself, and nested inside an attributes value
    with pytest.raises(ForbiddenError):
        await fields.update_fields(entity_id=version_id, fields={"approval": approved})
    with pytest.raises(ForbiddenError):
        await fields.update_fields(
            entity_id=version_id, fields={"attributes": {"approval": approved}}
        )
    with pytest.raises(ForbiddenError):
        await fields.update_fields(
            entity_id="commercial:acme:cursor:workload_identity:w1",
            fields={"attributes": {"approval": approved}},
        )
    assert repo.method_calls == []
    assert auditor.method_calls == []
