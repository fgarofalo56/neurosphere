"""Authorization and no-bypass suite for the CI/CD registration check (PRP-129 item 7).

=========================  ===================================================================
Dimension                  Expected
=========================  ===================================================================
no role                    403 ``permission_missing``, denial recorded, no check record
viewer without permission  (a security auditor) 403, denial recorded
wrong cloud                403 (a Government-domain assignment is clipped by derivation)
expired assignment         403 once the viewer assignment lapsed
foreign id                 same answer as a missing id (other domain, customer, cloud)
no bypass                  never calls the action executor, CatalogService, a platform-control
                           handler or HITL; nothing outside the package reads a check result
role permissions           viewer (the role to give a CI principal) holds no write permission
secrets                    no bearer token in any log line or audit record
=========================  ===================================================================
"""

from __future__ import annotations

import ast
import logging
import sys
from pathlib import Path
from typing import Any, Final

import pytest
from neurosphere_core.auth.scope import ROLE_PERMISSIONS, Permission, Role

_HARNESS = Path(__file__).resolve().parents[3] / "services/api/tests"
if str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))

from governance_checks_api.gov_check_support import (  # noqa: E402  # pyright: ignore[reportMissingImports]
    CI_APP,
    EXPIRED,
    GHOST,
    NO_ROLE,
    OPS_V1,
    PATH,
    TRIAGE_V2,
    WRONG_CLOUD,
    body,
    build,
)

ROOT: Final = Path(__file__).resolve().parents[3]
FORBIDDEN_FOR_CI: Final = {
    Permission.ACTION_PROPOSE,
    Permission.ACTION_APPROVE,
    Permission.ACTION_EXECUTE,
    Permission.CATALOG_CURATE,
    Permission.CONFIG_MANAGE,
    Permission.POLICY_MANAGE,
    Permission.GOVPOLICY_MANAGE,
}


def _check_records(w: Any) -> list[Any]:
    out = []
    for chain in ("contoso.finance", "contoso.operations", "contoso.read-audit"):
        out += [r for r in w.records(chain) if r.operation == "governance.registration_check"]
    return out


@pytest.mark.parametrize("who", [NO_ROLE, WRONG_CLOUD, EXPIRED])
def test_denied_callers_get_403_a_denial_and_no_check(who: str) -> None:
    w = build()
    if who == EXPIRED:
        w.world.h.clock.advance(5)
    response = w.world.h.client.post(PATH, json=body(), headers=w.world.h.auth(who))
    assert response.status_code == 403
    assert response.json()["reason"] == "permission_missing"
    assert [(a.permission, a.path) for a in w.denials.attempts] == [("registration.check", PATH)]
    assert _check_records(w) == []
    assert "triage" not in response.text


def test_security_auditor_is_denied() -> None:
    from ui_adapters_api.adapter_support import AUDITOR  # pyright: ignore[reportMissingImports]

    w = build()
    response = w.world.h.client.post(PATH, json=body(), headers=w.world.h.auth(AUDITOR))
    assert response.status_code == 403
    assert len(w.denials.attempts) == 1


def _stable(response: Any) -> Any:
    payload = response.json()
    payload.pop("check_id")
    payload.pop("decided_at")
    return payload


@pytest.mark.parametrize(
    "foreign",
    [
        OPS_V1,  # another domain of the same customer
        "commercial:fabrikam:foundry:agent_version:triage-bot/v2",  # another customer
        "government:contoso:foundry:agent_version:triage-bot/v2",  # another cloud
    ],
)
def test_foreign_ids_are_indistinguishable_from_missing(foreign: str) -> None:
    w = build()
    missing = w.post(CI_APP, body(agent_version_id=GHOST))
    other = w.post(CI_APP, body(agent_version_id=foreign))
    assert missing.status_code == other.status_code == 200
    assert _stable(missing) == _stable(other)
    assert all(c["evidence_ref"] is None for c in other.json()["checks"])
    # The audit record of a foreign lookup names no foreign entity either.
    for record in _check_records(w):
        assert record.subject.target.canonical_id != foreign


def test_the_check_never_reaches_a_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    import neurosphere_api.catalog.service as catalog_service
    import neurosphere_core.hitl as hitl

    calls: list[str] = []

    def trap(name: str) -> Any:
        def forbidden(*args: object, **kwargs: object) -> Any:
            calls.append(name)
            raise AssertionError(f"{name} called")

        return forbidden

    for attr in dir(catalog_service.CatalogService):
        if not attr.startswith("_") and callable(getattr(catalog_service.CatalogService, attr)):
            monkeypatch.setattr(
                catalog_service.CatalogService, attr, trap("CatalogService." + attr)
            )
    monkeypatch.setattr(catalog_service.CatalogService, "__init__", trap("CatalogService()"))
    for attr in dir(hitl.HitlService):
        if not attr.startswith("_") and callable(getattr(hitl.HitlService, attr)):
            monkeypatch.setattr(hitl.HitlService, attr, trap("HitlService." + attr))
    import neurosphere_core.actions as actions

    for name in dir(actions):
        target = getattr(actions, name)
        if isinstance(target, type) and "Executor" in name:
            for attr in dir(target):
                if not attr.startswith("_") and callable(getattr(target, attr)):
                    monkeypatch.setattr(target, attr, trap(f"{name}.{attr}"))
    w = build()
    for payload in (body(), body(agent_version_id=GHOST), body(agent_version_id=OPS_V1)):
        assert w.post(CI_APP, payload).status_code == 200
    assert calls == []


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
        elif isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
    return names


def test_route_package_imports_no_writer() -> None:
    package = ROOT / "services/api/neurosphere_api/governance/checks"
    forbidden = (
        "neurosphere_api.actions",
        "neurosphere_api.catalog.service",
        "neurosphere_api.hitl",
        "neurosphere_core.actions",
        "neurosphere_core.hitl",
        "neurosphere_core.platform_control",
        "neurosphere_api.admin.platform",
    )
    for path in package.glob("*.py"):
        for name in _imports(path):
            assert not name.startswith(forbidden), f"{path.name} imports {name}"


def test_no_code_outside_the_package_reads_a_check_result() -> None:
    allowed = (
        "packages/core/neurosphere_core/governance/checks/",
        "services/api/neurosphere_api/governance/checks/",
        "services/api/neurosphere_api/runtime/builders/governance_checks.py",
        "services/api/neurosphere_api/routers.py",  # the router registration hook only
    )
    offenders = []
    for root in ("packages", "services", "connectors"):
        for path in (ROOT / root).rglob("*.py"):
            rel = path.relative_to(ROOT).as_posix()
            if "/tests/" in rel or rel.startswith(allowed) or ".venv" in rel:
                continue
            names = _imports(path)
            if any(
                n.startswith(
                    ("neurosphere_core.governance.checks", "neurosphere_api.governance.checks")
                )
                for n in names
            ):
                offenders.append(rel)
            text = path.read_text(encoding="utf-8")
            if "app.state.governance_checks" in text or '"governance_checks"' in text:
                if not rel.endswith(("runtime/status.py", "runtime/builders/__init__.py")):
                    offenders.append(rel)
    assert offenders == []


def test_the_ci_role_holds_no_write_permission() -> None:
    viewer = ROLE_PERMISSIONS[Role.VIEWER]
    assert Permission.REGISTRATION_CHECK in viewer
    assert not viewer & FORBIDDEN_FOR_CI
    # GD-45: the other read-class roles hold it too; the auditor and investigator never do.
    holders = {r for r, perms in ROLE_PERMISSIONS.items() if Permission.REGISTRATION_CHECK in perms}
    assert holders == {Role.VIEWER, Role.ANALYST, Role.DOMAIN_STEWARD, Role.ADMIN}


def test_no_token_in_logs_or_audit(caplog: pytest.LogCaptureFixture) -> None:
    w = build()
    headers = w.world.h.auth(CI_APP, idtyp="app")
    token = headers["Authorization"].split(" ", 1)[1]
    with caplog.at_level(logging.DEBUG):
        w.client.post(PATH, json=body(), headers=headers)
        w.client.post(PATH, json=body(agent_version_id=GHOST), headers=headers)
        w.client.post(PATH, json={**body(), "x": 1}, headers=headers)
    assert token not in caplog.text
    assert "contoso/triage-bot/runs/42" not in caplog.text
    for record in _check_records(w):
        dumped = record.model_dump_json()
        assert token not in dumped and "Bearer" not in dumped
        assert TRIAGE_V2 in dumped or "registration-check" in dumped
