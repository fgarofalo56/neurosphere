"""ABAC negative suite for the lineage export routes (PRP-121 item 7).

The suite world serves the real router table, so both routes are mounted at their canonical
``/api/v1/catalog/lineage-export/...`` path and at the ``/catalog/lineage-export/...`` alias:

* ``GET  /domains/{domain}/preview``: ``data.read`` on the path domain (audited read)
* ``POST /domains/{domain}/drafts``: ``action.propose`` on the path domain

=====================================  ====================================================
Dimension                              Expected outcome
=====================================  ====================================================
no role / expired assignment           403 (``permission_missing`` or ``target_out_of_scope``)
viewer on the draft                    403, nothing drafted
steward of another domain              403 on both routes, nothing shown or drafted
wrong customer (other deployment)      the first customer's lineage never appears or moves
wrong cloud (Government domain id)     403, nothing shown or drafted
body-supplied scope keys               ignored: the export carries the caller's scope
=====================================  ====================================================
"""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_api.actions import configure_action_plane
from neurosphere_api.hitl import RecheckerReviewerAuthorizer
from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_contracts.catalog.v1.reads import ReadsRelation
from neurosphere_core.actions import (
    ActionService,
    GrantTablePermissionRechecker,
    InMemoryExecutionControl,
    InMemoryIntentStore,
    RecordingActionAuditor,
)
from neurosphere_core.catalog.lineage_export import parse_export_diff
from neurosphere_core.catalog.repo import InMemoryCatalogRepository
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicyRegistry,
)

from .test_agent_match import writer_scope
from .test_catalog_access import (
    EXPIRED_OID,
    FIN_ID,
    GOV_FIN_ID,
    NO_ROLE_OID,
    OPS_ID,
    VIEWER_FAB,
    VIEWER_FIN,
    asset,
    audit_text,
    bearer_for,
    example,
)
from .test_catalog_access import _seed_principal as seed_principal  # pyright: ignore[reportPrivateUsage]
from .test_catalog_identity import STEWARD_FAB, STEWARD_FIN, STEWARD_OPS
from .world import Deployment, World, at, principal_id_for, run

PREFIXES = {"canonical": "/api/v1/catalog/lineage-export", "alias": "/catalog/lineage-export"}
PREFIX_IDS = list(PREFIXES)
NS = "commercial:contoso"
FIN_REF = "main.finance.ledger"
OPS_REF = "main.ops.secret_table"
KEY = "idem-lineage-authz-0001"
#: Path-domain denials: no role at all, or a role that does not reach the path domain.
DENIED = {"permission_missing", "target_out_of_scope"}


def _agent(name: str, domain: str) -> Any:
    from neurosphere_contracts.catalog.v1.agent import Agent

    raw = example("agent.minimal-and-typical.json")
    raw.update(
        id=f"{NS}:foundry:agent:{name}",
        customer_id="contoso",
        domain_id=domain,
        current_version_id=None,
        external_agent_id=None,
        version=1,
        etag="caller-etag",
        display_name=f"Agent {name}",
    )
    return Agent.model_validate(raw)


def _reads(name: str, who: str, what: str, domain: str) -> ReadsRelation:
    raw = example("reads.inferred.json")
    raw.update(
        id=f"{NS}:neurosphere:reads:{name}",
        source_id=f"{NS}:foundry:agent:{who}",
        target_id=f"{NS}:foundry:grounding_source:{what}",
        customer_id="contoso",
        domain_id=domain,
        version=1,
        etag="caller-etag",
        status="asserted",
    )
    return ReadsRelation.model_validate(raw)


def _plane(dep: Deployment) -> InMemoryIntentStore:
    rechecker = GrantTablePermissionRechecker()
    for who in (STEWARD_FIN, STEWARD_OPS, STEWARD_FAB):
        rechecker.grant(principal_id_for(who), who.customer, who.domain_id, "action.propose")
    intents = InMemoryIntentStore()
    control = InMemoryExecutionControl()
    policies = ReviewPolicyRegistry()
    configure_action_plane(
        dep.app,
        action_service=ActionService(
            intents,
            auditor=RecordingActionAuditor(),
            rechecker=rechecker,
            execution_control=control,
        ),
        intent_store=intents,
        hitl_service=HitlService(
            InMemoryHitlStore(),
            DecisionLog(dep.audit_repo, InMemoryDecisionStore()),
            dep.audit_repo,
            policies,
            RecheckerReviewerAuthorizer(rechecker),
        ),
        review_policies=policies,
        write_targets=WriteTargetRegistry(),
        permission_rechecker=rechecker,
        execution_control=control,
        audit_repository=dep.audit_repo,
    )
    return intents


class Installed:
    def __init__(self, world: World) -> None:
        self.world = world
        self.intents: dict[str, InMemoryIntentStore] = {}


def install(world: World) -> Installed:
    repo = InMemoryCatalogRepository()
    scope = writer_scope()

    async def seed() -> None:
        await repo.create_entity(scope, _agent("fin-bot", FIN_ID))
        await repo.create_entity(scope, _agent("ops-bot", OPS_ID))
        await repo.create_entity(scope, asset("fin-ledger", FIN_ID, resource_ref=FIN_REF))
        await repo.create_entity(scope, asset("ops-table", OPS_ID, resource_ref=OPS_REF))
        await repo.put_edge(scope, _reads("r-fin", "fin-bot", "fin-ledger", FIN_ID), None)
        await repo.put_edge(scope, _reads("r-ops", "ops-bot", "ops-table", OPS_ID), None)

    run(seed())
    out = Installed(world)
    for name, dep in world.deployments.items():
        dep.app.state.catalog_repository = (
            repo if name == "contoso" else InMemoryCatalogRepository()
        )
        dep.app.state.catalog_clock = dep.clock.dt
        dep.app.state.audit_repository = dep.audit_repo
        out.intents[name] = _plane(dep)
    seed_principal(world["contoso"], NO_ROLE_OID, roles=())
    return out


@pytest.fixture
def fresh(world: World) -> Installed:
    return install(world)


def path(prefix: str, tail: str, domain: str = FIN_ID) -> str:
    return f"{PREFIXES[prefix]}/domains/{domain}/{tail}"


def preview(dep: Deployment, prefix: str, headers: dict[str, str], domain: str = FIN_ID) -> Any:
    return dep.client.get(
        path(prefix, "preview", domain), headers=headers, params={"target_system": "unity_catalog"}
    )


def draft(
    dep: Deployment, prefix: str, headers: dict[str, str], domain: str = FIN_ID, **extra: Any
) -> Any:
    body = {"target_system": "unity_catalog", "idempotency_key": KEY, **extra}
    return dep.client.post(path(prefix, "drafts", domain), headers=headers, json=body)


def drafted(installed: Installed, customer: str = "contoso") -> list[Any]:
    store = installed.intents[customer]
    found: list[Any] = []
    for domain in (FIN_ID, OPS_ID, GOV_FIN_ID, "commercial:fabrikam:catalog:domain:finance"):
        found.extend(run(store.list(customer, domain)).items)
    return found


def test_every_lineage_export_route_has_a_case() -> None:
    from fastapi.routing import APIRoute
    from neurosphere_api.catalog.lineage_export import build_router

    served = {
        (r.path, m)
        for r in build_router().routes
        if isinstance(r, APIRoute)
        for m in sorted(r.methods or ())
    }
    assert served == {("/domains/{domain}/preview", "GET"), ("/domains/{domain}/drafts", "POST")}


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_a_steward_is_served_so_the_refusals_are_real(fresh: Installed, prefix: str) -> None:
    dep = fresh.world["contoso"]
    shown = preview(dep, prefix, dep.bearer(VIEWER_FIN))
    assert shown.status_code == 200, shown.text
    assert FIN_REF in shown.text and OPS_REF not in shown.text
    made = draft(dep, prefix, dep.bearer(STEWARD_FIN))
    assert made.status_code == 201, made.text
    assert len(drafted(fresh)) == 1
    text = audit_text(dep)
    assert "catalog.lineage_export_preview" in text
    assert "catalog.lineage_export_draft" in text


@pytest.mark.parametrize("prefix", PREFIX_IDS)
@pytest.mark.parametrize("who", ["no-role", "expired"])
def test_no_role_and_expired_are_denied(fresh: Installed, prefix: str, who: str) -> None:
    world = fresh.world
    dep = world["contoso"]
    if who == "expired":
        from neurosphere_core.auth.scope import PolicyRoleAssignment, Role

        seed_principal(
            dep,
            EXPIRED_OID,
            roles=(
                PolicyRoleAssignment(
                    assignment_id="ra-expiring",
                    role=Role.DOMAIN_STEWARD,
                    domain_ids=(FIN_ID,),
                    expires_at=at(10),
                ),
            ),
        )
        world.clock.advance(11)
    headers = bearer_for(dep, NO_ROLE_OID if who == "no-role" else EXPIRED_OID)
    for response in (preview(dep, prefix, headers), draft(dep, prefix, headers)):
        assert response.status_code == 403, response.text
        assert response.json()["reason"] in DENIED
        assert FIN_REF not in response.text
    assert drafted(fresh) == []


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_a_viewer_cannot_draft(fresh: Installed, prefix: str) -> None:
    dep = fresh.world["contoso"]
    response = draft(dep, prefix, dep.bearer(VIEWER_FIN))
    assert response.status_code == 403
    assert response.json()["reason"] in DENIED
    assert drafted(fresh) == []


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_a_steward_of_another_domain_sees_and_drafts_nothing(fresh: Installed, prefix: str) -> None:
    dep = fresh.world["contoso"]
    ops = dep.bearer(STEWARD_OPS)
    for response in (preview(dep, prefix, ops), draft(dep, prefix, ops)):
        assert response.status_code == 403, response.text
        assert FIN_REF not in response.text
    assert drafted(fresh) == []


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_another_customer_sees_and_moves_nothing(fresh: Installed, prefix: str) -> None:
    fab = fresh.world["fabrikam"]
    for response in (
        preview(fab, prefix, fab.bearer(VIEWER_FAB), FIN_ID),
        draft(fab, prefix, fab.bearer(STEWARD_FAB), FIN_ID),
    ):
        assert response.status_code in (403, 404), response.text
        assert FIN_REF not in response.text
    assert drafted(fresh) == [] and drafted(fresh, "fabrikam") == []


@pytest.mark.parametrize("prefix", PREFIX_IDS)
def test_a_government_domain_id_is_refused(fresh: Installed, prefix: str) -> None:
    dep = fresh.world["contoso"]
    headers = dep.bearer(STEWARD_FIN)
    for response in (
        preview(dep, prefix, headers, GOV_FIN_ID),
        draft(dep, prefix, headers, GOV_FIN_ID),
    ):
        assert response.status_code == 403, response.text
        assert FIN_REF not in response.text
    assert drafted(fresh) == []


@pytest.mark.parametrize("prefix", PREFIX_IDS)
@pytest.mark.parametrize(
    ("field", "value"),
    [("customer_id", "fabrikam"), ("cloud", "government"), ("domain_id", OPS_ID)],
)
def test_body_supplied_scope_is_ignored(
    fresh: Installed, prefix: str, field: str, value: str
) -> None:
    dep = fresh.world["contoso"]
    response = draft(dep, prefix, dep.bearer(STEWARD_FIN), **{field: value})
    assert response.status_code == 201, response.text
    (stored,) = drafted(fresh)
    export = parse_export_diff(stored.intent.proposed_diff).export
    assert (export.cloud.root, export.customer_id.root, export.domain_id.root) == (
        "commercial",
        "contoso",
        FIN_ID,
    )
    assert OPS_REF not in {e.external_target_ref.root for e in export.edges}
