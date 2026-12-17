"""ABAC negative suite for the gateway enforcement routes (PRP-112 item 7, criterion 10).

The suite world serves the real router table, so ``/api/v1/governance/enforcement/gateway`` is
mounted; ``security.governance_policy.govpolicy_world`` installs the governance plane and the
action plane (no write connector, no gateway registry) on each deployment, and each customer
publishes a ``model_allow_list`` policy, so the lifecycle creates a ``gateway`` binding. Every
one of the 6 operations gets a deny case per dimension, none skipped:

=========================  ===================================================================
Dimension                  Expected refusal
=========================  ===================================================================
no role                    403, denial recorded, nothing written
permission missing         403: investigator for reads; viewer, analyst, auditor for record
                           and check (``govpolicy.manage``); viewer, admin, auditor for apply
                           and remove (``action.propose``)
wrong domain               403 ``target_out_of_scope`` naming the path domain
wrong customer             401 for another tenant's token; 403 for another customer's domain
wrong cloud                403 for a Government domain on a Commercial deployment
expired assignment         403 ``target_out_of_scope`` once the steward assignment lapsed
=========================  ===================================================================

A binding id of another domain, customer or cloud answers 404 with a body identical to a missing
id's once the id is masked. No route writes a binding's ``mode`` (PRP-108's
``enforcement_mode_change`` alone does).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import pytest
from neurosphere_core.auth.scope import Role

from ..governance_policy.govpolicy_world import EXPIRES_IN, Extra, GovDep, GovWorld, install
from .world import CUSTOMERS, DOMAINS, Who, World, build_world, domain_id, run

BASE: Final = "/api/v1/governance/enforcement/gateway"
FIN: Final = "finance"
OPS: Final = "operations"
MISSING_BINDING: Final = "b-" + "0" * 32
INTENT: Final = "00000000-0000-4000-8000-00000000beef"
GATEWAY_ID: Final = "gw-" + "e" * 32
_SERVICE: Final = (
    Path(__file__).resolve().parents[3]
    / "services/api/neurosphere_api/governance/enforcement/gateway"
)


def _policy_id(customer: str) -> str:
    return "fin-models" if customer == "contoso" else "fab-models"


def _allow_rule(customer: str) -> dict[str, Any]:
    return {
        "rule_id": "model-allow",
        "kind": "model_allow_list",
        "severity": None,
        "applies_to": {"entity_types": [], "tags": [], "environments": [], "entity_ids": []},
        "params": {
            "allowed_models": [{"model_name": "gpt-4o"}],
            "allowed_deployment_ids": [
                f"commercial:{customer}:foundry:model_deployment:eastus2/chat-prod"
            ],
        },
    }


@dataclass
class Seeded:
    gw: GovWorld
    bindings: dict[str, str]

    def __getitem__(self, customer: str) -> GovDep:
        return self.gw[customer]


def _seed(world: World) -> Seeded:
    gw = install(world)
    bindings: dict[str, str] = {}
    for customer in CUSTOMERS:
        gd = gw[customer]
        steward = Who(customer, FIN, Role.DOMAIN_STEWARD)
        created = gd.dep.client.request(
            "POST",
            f"/api/v1/governance/policy/domains/{gd.domain(FIN)}/policies",
            headers=gd.dep.bearer(steward),
            json={
                "policy_id": _policy_id(customer),
                "display_name": "Finance models",
                "severity": "medium",
                "mode": "audit",
                "rules": [_allow_rule(customer)],
            },
        )
        assert created.status_code == 201, created.text

        scope = gd.scope_of(steward)

        async def publish(gd: GovDep = gd, customer: str = customer, scope: Any = scope) -> str:
            stored = await gd.plane.policies.get(customer, _policy_id(customer))
            assert stored is not None
            await gd.publish_directly(scope, stored)
            found = await gd.plane.bindings.list(
                customer, point="gateway", policy_id=_policy_id(customer)
            )
            assert len(found) == 1
            return found[0].binding.binding_id.root

        bindings[customer] = run(publish())
    return Seeded(gw=gw, bindings=bindings)


@pytest.fixture(scope="module")
def seeded() -> Seeded:
    """Read-only for the deny cases: every one asserts that it wrote nothing."""
    return _seed(build_world())


@pytest.fixture(scope="module")
def lapsed() -> Seeded:
    seeded = _seed(build_world())
    gd = seeded["contoso"]
    live = _call(gd, ROUTES[0], gd.bearer_extra(Extra.EXPIRED))
    assert live.status_code == 200, "the assignment must work before it lapses"
    seeded.gw.world.clock.advance(EXPIRES_IN + 1)
    return seeded


@pytest.fixture(scope="module")
def allowed() -> Seeded:
    return _seed(build_world())


# -- routes ---------------------------------------------------------------------------------

Need = str  # "read" | "manage" | "propose"


def _apply_body() -> dict[str, Any]:
    return {"rollout": "canary", "gateway_id": GATEWAY_ID, "idempotency_key": "govgw-suite-0001"}


def _remove_body() -> dict[str, Any]:
    return {"gateway_id": GATEWAY_ID, "idempotency_key": "govgw-suite-0002"}


@dataclass(frozen=True)
class Route:
    name: str
    method: str
    template: str  # {d} domain, {b} binding id
    need: Need
    body: Callable[[], Any]

    def path(self, domain: str, binding_id: str) -> str:
        return self.template.format(d=domain, b=binding_id)

    @property
    def has_id(self) -> bool:
        return "{b}" in self.template


ROUTES: Final[tuple[Route, ...]] = (
    Route("binding-list", "GET", "/domains/{d}/bindings", "read", lambda: None),
    Route("binding-get", "GET", "/domains/{d}/bindings/{b}", "read", lambda: None),
    Route("binding-apply", "POST", "/domains/{d}/bindings/{b}/apply", "propose", _apply_body),
    Route("binding-remove", "POST", "/domains/{d}/bindings/{b}/remove", "propose", _remove_body),
    Route(
        "binding-record",
        "POST",
        "/domains/{d}/bindings/{b}/record",
        "manage",
        lambda: {"intent_id": INTENT},
    ),
    Route("binding-check", "POST", "/domains/{d}/bindings/{b}/check", "manage", lambda: {}),
)
ID_ROUTES: Final = tuple(r for r in ROUTES if r.has_id)

LACKING: Final[dict[Need, tuple[Role, ...]]] = {
    "read": (Role.INTERACTION_INVESTIGATOR,),
    "manage": (Role.VIEWER, Role.ANALYST, Role.SECURITY_AUDITOR),
    "propose": (Role.VIEWER, Role.ADMIN, Role.SECURITY_AUDITOR),
}
LACKING_CASES: Final = tuple((route, role) for route in ROUTES for role in LACKING[route.need])


def _call(
    gd: GovDep,
    route: Route,
    headers: dict[str, str],
    *,
    domain: str | None = None,
    binding_id: str | None = None,
) -> Any:
    target = domain if domain is not None else gd.domain(FIN)
    bid = binding_id if binding_id is not None else MISSING_BINDING
    return gd.dep.client.request(
        route.method, BASE + route.path(target, bid), headers=headers, json=route.body()
    )


def _headers_for(gd: GovDep, role: Role) -> dict[str, str]:
    if role is Role.INTERACTION_INVESTIGATOR:
        return gd.bearer_extra(Extra.INVESTIGATOR)
    return gd.dep.bearer(Who(gd.customer, FIN, role))


async def _state_of(seeded: Seeded) -> tuple[Any, ...]:
    out: list[Any] = []
    for customer in CUSTOMERS:
        gd = seeded[customer]
        bindings = await seeded.gw.stores.bindings.list(customer, include_retired=True)
        tail = await gd.dep.audit_repo.tail(f"{customer}.governance-policy")
        out.append(
            (
                sorted((s.binding.binding_id.root, s.etag) for s in bindings),
                gd.intents.create_calls + gd.intents.replace_calls,
                None if tail is None else tail.sequence,
            )
        )
    return tuple(out)


def _state(seeded: Seeded) -> tuple[Any, ...]:
    return run(_state_of(seeded))


def _assert_refused(
    seeded: Seeded,
    gd: GovDep,
    route: Route,
    headers: dict[str, str],
    *,
    status: int = 403,
    reason: str | None = None,
    recorded: bool = True,
    **where: Any,
) -> Any:
    before = _state(seeded)
    attempts = len(gd.dep.recorder.attempts)
    response = _call(gd, route, headers, **where)
    assert response.status_code == status, f"{route.name}: {response.status_code} {response.text}"
    if reason is not None:
        assert response.json()["reason"] == reason, response.text
    if recorded:
        assert len(gd.dep.recorder.attempts) == attempts + 1, "no denial was recorded"
    assert _state(seeded) == before, f"{route.name}: a refused call wrote something"
    return response


# -- the six dimensions ---------------------------------------------------------------------


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_no_role_is_denied(seeded: Seeded, route: Route) -> None:
    gd = seeded["contoso"]
    _assert_refused(
        seeded, gd, route, gd.bearer_extra(Extra.NO_ROLE), binding_id=seeded.bindings["contoso"]
    )


@pytest.mark.parametrize(
    ("route", "role"),
    LACKING_CASES,
    ids=[f"{r.name}-{role.value}" for r, role in LACKING_CASES],
)
def test_role_without_the_permission_is_denied(seeded: Seeded, route: Route, role: Role) -> None:
    gd = seeded["contoso"]
    _assert_refused(
        seeded, gd, route, _headers_for(gd, role), binding_id=seeded.bindings["contoso"]
    )


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_wrong_domain_is_denied(seeded: Seeded, route: Route) -> None:
    gd = seeded["contoso"]
    headers = gd.dep.bearer(Who("contoso", OPS, Role.DOMAIN_STEWARD))
    _assert_refused(
        seeded,
        gd,
        route,
        headers,
        reason="target_out_of_scope",
        binding_id=seeded.bindings["contoso"],
    )
    assert gd.dep.recorder.attempts[-1].domain_id == gd.domain(FIN)


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_another_customers_token_is_not_accepted(seeded: Seeded, route: Route) -> None:
    gd = seeded["contoso"]
    foreign = gd.bearer_extra(Extra.CONTROL, customer="fabrikam")
    _assert_refused(seeded, gd, route, foreign, status=401, recorded=False)
    world_foreign = seeded["fabrikam"].dep.bearer(Who("fabrikam", FIN, Role.DOMAIN_STEWARD))
    _assert_refused(seeded, gd, route, world_foreign, status=401, recorded=False)


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_another_customers_domain_is_denied(seeded: Seeded, route: Route) -> None:
    gd = seeded["contoso"]
    headers = gd.dep.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD))
    _assert_refused(
        seeded,
        gd,
        route,
        headers,
        domain=domain_id("fabrikam", FIN),
        binding_id=seeded.bindings["fabrikam"],
    )


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_another_clouds_domain_is_denied(seeded: Seeded, route: Route) -> None:
    gd = seeded["contoso"]
    headers = gd.dep.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD))
    _assert_refused(
        seeded,
        gd,
        route,
        headers,
        domain=domain_id("contoso", FIN, "government"),
        binding_id=seeded.bindings["contoso"],
    )


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_expired_assignment_is_denied(lapsed: Seeded, route: Route) -> None:
    gd = lapsed["contoso"]
    _assert_refused(
        lapsed,
        gd,
        route,
        gd.bearer_extra(Extra.EXPIRED),
        reason="target_out_of_scope",
        binding_id=lapsed.bindings["contoso"],
    )


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_no_token_is_401(seeded: Seeded, route: Route) -> None:
    _assert_refused(seeded, seeded["contoso"], route, {}, status=401, recorded=False)


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_an_in_scope_holder_reaches_the_route(allowed: Seeded, route: Route) -> None:
    """The deny cases are not vacuous: the right role in the right domain gets through."""
    gd = allowed["contoso"]
    role = Role.ANALYST if route.need == "propose" else Role.DOMAIN_STEWARD
    response = _call(
        gd,
        route,
        gd.dep.bearer(Who("contoso", FIN, role)),
        binding_id=allowed.bindings["contoso"],
    )
    assert response.status_code not in (401, 403), f"{route.name}: {response.text}"
    if route.name in ("binding-list", "binding-get"):
        assert response.status_code == 200, response.text


# -- out-of-scope ids are 404, indistinguishable from missing ----------------------------------


def _masked(response: Any, value: str) -> str:
    body = dict(response.json())
    correlation = body.pop("correlation_id", None)
    assert isinstance(correlation, str)
    return json.dumps(body, sort_keys=True).replace(value, "<id>")


def _assert_like_missing(
    gd: GovDep, route: Route, headers: dict[str, str], *, domain: str, hidden: str
) -> None:
    seen = _call(gd, route, headers, domain=domain, binding_id=hidden)
    missing = _call(gd, route, headers, domain=domain, binding_id=MISSING_BINDING)
    assert seen.status_code == missing.status_code == 404, f"{route.name}: {seen.text}"
    assert _masked(seen, hidden) == _masked(missing, MISSING_BINDING), (
        f"{route.name}: an out-of-scope binding is distinguishable from a missing one"
    )


def _holder(gd: GovDep, customer: str, domain: str, route: Route) -> dict[str, str]:
    role = Role.ANALYST if route.need == "propose" else Role.DOMAIN_STEWARD
    return gd.dep.bearer(Who(customer, domain, role))


@pytest.mark.parametrize("route", ID_ROUTES, ids=lambda r: r.name)
def test_a_binding_of_another_domain_is_404_like_a_missing_one(
    seeded: Seeded, route: Route
) -> None:
    gd = seeded["contoso"]
    before = _state(seeded)
    _assert_like_missing(
        gd,
        route,
        _holder(gd, "contoso", OPS, route),
        domain=gd.domain(OPS),
        hidden=seeded.bindings["contoso"],
    )
    assert _state(seeded) == before


@pytest.mark.parametrize("route", ID_ROUTES, ids=lambda r: r.name)
def test_a_binding_of_another_customer_is_404_like_a_missing_one(
    seeded: Seeded, route: Route
) -> None:
    gd = seeded["fabrikam"]
    before = _state(seeded)
    _assert_like_missing(
        gd,
        route,
        _holder(gd, "fabrikam", FIN, route),
        domain=gd.domain(FIN),
        hidden=seeded.bindings["contoso"],
    )
    assert _state(seeded) == before


def test_lists_never_carry_another_domain_customer_or_cloud(seeded: Seeded) -> None:
    for customer in CUSTOMERS:
        gd = seeded[customer]
        for name in DOMAINS:
            headers = gd.dep.bearer(Who(customer, name, Role.DOMAIN_STEWARD))
            response = _call(gd, ROUTES[0], headers, domain=gd.domain(name))
            assert response.status_code == 200, response.text
            for item in response.json()["items"]:
                binding = item["binding"]
                assert binding["domain_id"] == gd.domain(name)
                assert binding["customer_id"] == customer
                assert binding["cloud"] == "commercial"


# -- no route writes the binding mode -------------------------------------------------------


def test_no_route_writes_the_binding_mode(allowed: Seeded) -> None:
    gd = allowed["contoso"]
    binding_id = allowed.bindings["contoso"]

    def mode() -> str:
        stored = run(gd.plane.bindings.get("contoso", binding_id))
        assert stored is not None
        return str(stored.binding.mode.root if stored.binding.mode else None)

    before = mode()
    for route in ROUTES:
        _call(gd, route, _holder(gd, "contoso", FIN, route), binding_id=binding_id)
        assert mode() == before, f"{route.name} changed the binding mode"
    source = "\n".join(p.read_text(encoding="utf-8") for p in sorted(_SERVICE.glob("*.py")))
    assert "set_mode" not in source, "the gateway enforcement routes must never call set_mode"


# -- gateway_policy_apply is drafted only through the governance route ----------------------


def _hand_built_draft(customer: str, binding_id: str) -> dict[str, Any]:
    """A caller-built plan for a binding still in ``audit``: what the review's path A sent."""
    from neurosphere_core.governance.enforcement.gateway import (
        GatewayEnforcementPlan,
        OwnedProduct,
        apply_diff,
    )

    target = f"commercial:{customer}:neurosphere:enforcement_binding:{binding_id}"
    plan = GatewayEnforcementPlan(
        binding_id=binding_id,
        binding_target=target,
        policy_id=_policy_id(customer),
        policy_version=1,
        gateway_id=GATEWAY_ID,
        stage="apply",
        rollout="canary",
        products=(
            OwnedProduct(
                grant_id=f"commercial:{customer}:neurosphere:grant:g1", apply_record="apply-1"
            ),
        ),
        allowed_deployment_ids=(
            f"commercial:{customer}:foundry:model_deployment:eastus2/anything-goes",
        ),
        allowed_deployments=("anything-goes",),
    )
    return {
        "action_kind": "gateway_policy_apply",
        "target": {"canonical_id": target, "entity_type": "enforcement_binding"},
        "target_version": "gov-fragment-absent",
        "proposed_diff": apply_diff(plan).model_dump(mode="json", exclude_unset=True),
        "idempotency_key": "govgw-generic-0001",
        "channel": "rest",
    }


def test_the_generic_intents_route_refuses_gateway_policy_apply(allowed: Seeded) -> None:
    """Path A: an ``action.propose`` holder cannot draft the kind with a hand-built plan."""
    gd = allowed["contoso"]
    binding_id = allowed.bindings["contoso"]
    before = _state(allowed)
    response = gd.dep.client.request(
        "POST",
        f"/api/v1/actions/domains/{gd.domain(FIN)}/intents",
        headers=gd.dep.bearer(Who("contoso", FIN, Role.ANALYST)),
        json=_hand_built_draft("contoso", binding_id),
    )
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "governed_route_required", response.text
    assert _state(allowed) == before, "a refused generic draft wrote something"
