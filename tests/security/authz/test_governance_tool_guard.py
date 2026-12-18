"""ABAC negative suite for the tool-call guard routes (PRP-113 item 7, criterion 10).

The suite world serves the real router table, so ``/api/v1/governance/enforcement/tools`` is
mounted; ``security.governance_policy.govpolicy_world`` installs the governance plane on each
deployment, and each customer publishes a ``data_sensitivity_access`` policy, so the lifecycle
creates ``tool_call``, ``mcp_server`` and ``mcp_client`` bindings. Both read routes get a deny
case per dimension, none skipped:

=========================  ===================================================================
Dimension                  Expected refusal
=========================  ===================================================================
no role                    403, denial recorded, nothing written
permission missing         403 for the investigator (no ``govpolicy.read``)
wrong domain               403 ``target_out_of_scope`` naming the path domain
wrong customer             401 for another tenant's token; 403 for another customer's domain
wrong cloud                403 for a Government domain on a Commercial deployment
expired assignment         403 ``target_out_of_scope`` once the steward assignment lapsed
=========================  ===================================================================

An in-scope steward reads only its own domain's bindings: no binding, policy or domain id of
another domain, customer or cloud appears in either body.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Final

import pytest
from neurosphere_core.auth.scope import Role

from ..governance_policy.govpolicy_world import EXPIRES_IN, Extra, GovDep, GovWorld, install
from .world import CUSTOMERS, Who, World, build_world, domain_id, run

BASE: Final = "/api/v1/governance/enforcement/tools"
FIN: Final = "finance"
OPS: Final = "operations"
ROUTES: Final = ("/bindings", "/decisions/summary")


def _policy_id(customer: str) -> str:
    return "fin-tool-pii" if customer == "contoso" else "fab-tool-pii"


def _pii_rule() -> dict[str, Any]:
    return {
        "rule_id": "pii-read",
        "kind": "data_sensitivity_access",
        "severity": None,
        "applies_to": {"entity_types": [], "tags": [], "environments": [], "entity_ids": []},
        "params": {
            "sensitivity_categories": ["pii"],
            "access": "read_or_write",
            "allowed_when": "agent_version_approved",
        },
    }


@dataclass
class Seeded:
    gw: GovWorld
    binding_ids: dict[str, set[str]]

    def __getitem__(self, customer: str) -> GovDep:
        return self.gw[customer]


def _seed(world: World) -> Seeded:
    gw = install(world)
    ids: dict[str, set[str]] = {}
    for customer in CUSTOMERS:
        gd = gw[customer]
        steward = Who(customer, FIN, Role.DOMAIN_STEWARD)
        created = gd.dep.client.request(
            "POST",
            f"/api/v1/governance/policy/domains/{gd.domain(FIN)}/policies",
            headers=gd.dep.bearer(steward),
            json={
                "policy_id": _policy_id(customer),
                "display_name": "Finance tool PII",
                "severity": "medium",
                "mode": "audit",
                "rules": [_pii_rule()],
            },
        )
        assert created.status_code == 201, created.text
        scope = gd.scope_of(steward)

        async def publish(
            gd: GovDep = gd, customer: str = customer, scope: Any = scope
        ) -> set[str]:
            stored = await gd.plane.policies.get(customer, _policy_id(customer))
            assert stored is not None
            await gd.publish_directly(scope, stored)
            found = await gd.plane.bindings.list(customer, policy_id=_policy_id(customer))
            points = {s.binding.point.root for s in found}
            assert {"tool_call", "mcp_server", "mcp_client"} <= points, points
            return {s.binding.binding_id.root for s in found}

        ids[customer] = run(publish())
    return Seeded(gw=gw, binding_ids=ids)


@pytest.fixture(scope="module")
def seeded() -> Seeded:
    return _seed(build_world())


@pytest.fixture(scope="module")
def lapsed() -> Seeded:
    seeded = _seed(build_world())
    gd = seeded["contoso"]
    live = _call(gd, ROUTES[0], gd.bearer_extra(Extra.EXPIRED))
    assert live.status_code == 200, "the assignment must work before it lapses"
    seeded.gw.world.clock.advance(EXPIRES_IN + 1)
    return seeded


def _call(gd: GovDep, route: str, headers: dict[str, str], *, domain: str | None = None) -> Any:
    target = domain if domain is not None else gd.domain(FIN)
    return gd.dep.client.request("GET", f"{BASE}/domains/{target}{route}", headers=headers)


async def _state_of(seeded: Seeded) -> tuple[Any, ...]:
    out: list[Any] = []
    for customer in CUSTOMERS:
        bindings = await seeded.gw.stores.bindings.list(customer, include_retired=True)
        out.append(sorted((s.binding.binding_id.root, s.etag) for s in bindings))
    return tuple(out)


def _assert_refused(
    seeded: Seeded,
    gd: GovDep,
    route: str,
    headers: dict[str, str],
    *,
    status: int = 403,
    reason: str | None = None,
    recorded: bool = True,
    domain: str | None = None,
) -> Any:
    before = run(_state_of(seeded))
    attempts = len(gd.dep.recorder.attempts)
    response = _call(gd, route, headers, domain=domain)
    assert response.status_code == status, f"{route}: {response.status_code} {response.text}"
    if reason is not None:
        assert response.json()["reason"] == reason, response.text
    if recorded:
        assert len(gd.dep.recorder.attempts) == attempts + 1, "no denial was recorded"
    assert run(_state_of(seeded)) == before, f"{route}: a refused call wrote something"
    return response


@pytest.mark.parametrize("route", ROUTES)
def test_no_role_is_denied(seeded: Seeded, route: str) -> None:
    gd = seeded["contoso"]
    _assert_refused(seeded, gd, route, gd.bearer_extra(Extra.NO_ROLE))


@pytest.mark.parametrize("route", ROUTES)
def test_role_without_govpolicy_read_is_denied(seeded: Seeded, route: str) -> None:
    gd = seeded["contoso"]
    _assert_refused(seeded, gd, route, gd.bearer_extra(Extra.INVESTIGATOR))


@pytest.mark.parametrize("route", ROUTES)
def test_wrong_domain_is_denied(seeded: Seeded, route: str) -> None:
    gd = seeded["contoso"]
    headers = gd.dep.bearer(Who("contoso", OPS, Role.DOMAIN_STEWARD))
    _assert_refused(seeded, gd, route, headers, reason="target_out_of_scope")
    assert gd.dep.recorder.attempts[-1].domain_id == gd.domain(FIN)


@pytest.mark.parametrize("route", ROUTES)
def test_another_customers_token_is_not_accepted(seeded: Seeded, route: str) -> None:
    gd = seeded["contoso"]
    foreign = gd.bearer_extra(Extra.CONTROL, customer="fabrikam")
    _assert_refused(seeded, gd, route, foreign, status=401, recorded=False)
    world_foreign = seeded["fabrikam"].dep.bearer(Who("fabrikam", FIN, Role.DOMAIN_STEWARD))
    _assert_refused(seeded, gd, route, world_foreign, status=401, recorded=False)


@pytest.mark.parametrize("route", ROUTES)
def test_another_customers_domain_is_denied(seeded: Seeded, route: str) -> None:
    gd = seeded["contoso"]
    headers = gd.dep.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD))
    _assert_refused(seeded, gd, route, headers, domain=domain_id("fabrikam", FIN))


@pytest.mark.parametrize("route", ROUTES)
def test_another_clouds_domain_is_denied(seeded: Seeded, route: str) -> None:
    gd = seeded["contoso"]
    headers = gd.dep.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD))
    _assert_refused(seeded, gd, route, headers, domain=domain_id("contoso", FIN, "government"))


@pytest.mark.parametrize("route", ROUTES)
def test_expired_assignment_is_denied(lapsed: Seeded, route: str) -> None:
    gd = lapsed["contoso"]
    _assert_refused(lapsed, gd, route, gd.bearer_extra(Extra.EXPIRED), reason="target_out_of_scope")


@pytest.mark.parametrize("route", ROUTES)
def test_no_token_is_401(seeded: Seeded, route: str) -> None:
    _assert_refused(seeded, seeded["contoso"], route, {}, status=401, recorded=False)


@pytest.mark.parametrize("role", [Role.DOMAIN_STEWARD, Role.VIEWER])
def test_an_in_scope_reader_sees_only_its_own_domain(seeded: Seeded, role: Role) -> None:
    """The deny cases are not vacuous, and nothing of another scope leaks into a body."""
    gd = seeded["contoso"]
    headers = gd.dep.bearer(Who("contoso", FIN, role))
    bindings = _call(gd, "/bindings", headers)
    summary = _call(gd, "/decisions/summary", headers)
    assert bindings.status_code == 200, bindings.text
    assert summary.status_code == 200, summary.text
    items = bindings.json()["items"]
    assert sorted(i["binding"]["point"] for i in items) == ["mcp_client", "mcp_server", "tool_call"]
    assert {i["binding"]["binding_id"] for i in items} <= seeded.binding_ids["contoso"]
    text = json.dumps(bindings.json()) + json.dumps(summary.json())
    for foreign in seeded.binding_ids["fabrikam"]:
        assert foreign not in text
    assert "fabrikam" not in text and gd.domain(OPS) not in text
