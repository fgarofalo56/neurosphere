"""PRP-115 item 5: a cut-off becomes a proposal through the one action plane, never an apply."""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any

import pytest

_ACTIONS_TESTS = Path(__file__).resolve().parents[1] / "actions_api"
if str(_ACTIONS_TESTS) not in sys.path:
    sys.path.insert(0, str(_ACTIONS_TESTS))

import asyncio  # noqa: E402

from action_plane_harness import (  # noqa: E402  # pyright: ignore[reportMissingImports]
    ALICE,
    BOB,
    CAROL,
    CUSTOMER,
    ERIN,
    FINANCE,
    OPERATIONS,
    Api,
    make_api,
    problem,
)
from budgets_support import (  # noqa: E402  # pyright: ignore[reportMissingImports]
    NOW,
    PRINCIPAL,
    budget_body,
    observation,
)
from neurosphere_api.admin.platform.service import PlatformAdminPlane  # noqa: E402
from neurosphere_api.authz import DenialRecorder  # noqa: E402
from neurosphere_api.finops.budgets import build_router  # noqa: E402
from neurosphere_api.finops.budgets.proposal import STATE_ATTRIBUTE, LiveGrantCap  # noqa: E402
from neurosphere_api.finops.dependencies import get_clock, get_ledger_store  # noqa: E402
from neurosphere_connector import build_manifest  # noqa: E402
from neurosphere_connector.write import DryRunResult, WriteRequest  # noqa: E402
from neurosphere_contracts.connectors.v1.connector_manifest import Granularity  # noqa: E402
from neurosphere_core.admin import InMemoryAdminConfigRepository  # noqa: E402
from neurosphere_core.admin.platform import PlatformAdmin  # noqa: E402
from neurosphere_core.admin.platform.budgets import BudgetAdmin  # noqa: E402
from neurosphere_core.admin.platform.domains import DomainRegistry  # noqa: E402
from neurosphere_core.errors import StaleVersionError  # noqa: E402
from neurosphere_core.gateway import GatewayRegistration, InMemoryGatewayStore  # noqa: E402
from neurosphere_core.gateway.mode import evaluate_permissions  # noqa: E402
from neurosphere_core.ledger import CostLedger, InMemoryLedgerStore  # noqa: E402

PATH = "/api/v1/finops/budgets"
GRANT = "commercial:contoso:catalog:grant:team-chat"
VERSION = "etag-fragment-1"
GW = "gw-" + "c" * 32
RID = (
    "/subscriptions/11111111-2222-4333-8444-555555555555/resourceGroups/rg"
    "/providers/Microsoft.ApiManagement/service/apim-demo"
)


class FakeCapConnector:
    """APIM cap connector stand-in: plans only; ``apply`` and friends explode."""

    def __init__(self) -> None:
        self.current_version = VERSION
        self.gateway = type("Ref", (), {"gateway_id": GW})()
        self.dry_runs: list[WriteRequest] = []
        self.forbidden_calls: list[str] = []

    @property
    def manifest(self) -> Any:
        return build_manifest(
            name="apim-gateway",
            version="0.1.0",
            capabilities=["health_reporting"],
            supported_clouds=["commercial"],
            granularity=Granularity(time_grain="unknown", subject_level="deployment"),
            scopes=["https://management.azure.com/.default"],
            write_actions=["budget_cap_change"],
        )

    @property
    def advisory(self) -> bool:
        return False

    async def dry_run(self, request: WriteRequest) -> DryRunResult:
        self.dry_runs.append(request)
        if request.target_version != self.current_version:
            raise StaleVersionError("fragment changed", reason="target_version_changed")
        return DryRunResult(
            target=request.target,
            target_version=request.target_version,
            planned_diff=request.proposed_diff,
            would_change=True,
        )

    async def apply(self, request: WriteRequest) -> Any:
        self.forbidden_calls.append("apply")
        raise AssertionError("the API must never apply a change")

    async def verify(self, request: WriteRequest) -> Any:
        self.forbidden_calls.append("verify")
        raise AssertionError("the API must never verify a change")

    async def rollback(self, applied: Any) -> Any:
        self.forbidden_calls.append("rollback")
        raise AssertionError("the API must never roll back a change")


class FakeReader:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def read(self, scope: Any, domain_id: str, grant_id: str) -> LiveGrantCap | None:
        self.calls.append((domain_id, grant_id))
        if grant_id != GRANT:
            return None
        return LiveGrantCap(
            target_version=VERSION,
            target_kind="model_deployment",
            counter_key="subscription",
            metric_namespace="neurosphere",
            tokens_per_minute=1000,
            token_quota=50000,
            quota_period="month",
        )


class World:
    def __init__(self, api: Api, connector: FakeCapConnector | None, reader: FakeReader) -> None:
        self.api = api
        self.connector = connector
        self.reader = reader

    def propose(self, who: str | None = ALICE, **over: Any) -> Any:
        body = {
            "grant_id": GRANT,
            "reduction_percent": 20,
            "idempotency_key": "idem-2026-10-20-cap-bud-0001",
            **over,
        }
        headers = self.api.h.auth(who) if who else {}
        return self.api.h.client.post(
            f"{PATH}/fin-monthly/cutoff-proposal", json=body, headers=headers
        )


def _world(
    *,
    spend: str = "1100.00",
    connector: bool = True,
    reader: bool = True,
    denials: DenialRecorder | None = None,
) -> World:
    api = make_api(with_connector=False, denials=denials)
    cap = FakeCapConnector() if connector else None
    if cap is not None:
        api.registry.register(cap)
    repo = InMemoryAdminConfigRepository(cloud="commercial")
    registry = DomainRegistry(repo)
    admin = PlatformAdmin(
        domains=None,  # type: ignore[arg-type]
        registry=registry,
        budgets=BudgetAdmin(repo, registry),
        price_sheets=None,  # type: ignore[arg-type]
        review_policy=None,  # type: ignore[arg-type]
    )
    store = InMemoryLedgerStore()

    async def seed() -> None:
        await repo.create(
            CUSTOMER,
            "budget",
            "fin-monthly",
            budget_body("fin-monthly", FINANCE),
            updated_by=PRINCIPAL,
        )
        await repo.create(
            CUSTOMER,
            "budget",
            "ops-monthly",
            budget_body("ops-monthly", OPERATIONS),
            updated_by=PRINCIPAL,
        )
        await CostLedger(store).record("contoso", "r1", "tokens", observation("a", spend, FINANCE))

    async def seed_gateway() -> InMemoryGatewayStore:
        gws = InMemoryGatewayStore()
        await gws.create(
            GatewayRegistration.model_validate(
                {
                    "id": GW,
                    "customer_id": "contoso",
                    "domain_id": FINANCE,
                    "cloud": "commercial",
                    "arm_resource_id": RID,
                    "name": "apim-demo",
                    "tier": "standard_v2",
                    "created_at": NOW,
                    "updated_at": NOW,
                    "registered_by": "pn-admin",
                    "mode": "manage",
                    "mode_changed_by": "pn-x",
                    "mode_changed_at": NOW,
                    "mode_revision": 1,
                    "preflight": evaluate_permissions(
                        [{"actions": ["Microsoft.ApiManagement/service/*"]}], now=NOW
                    ),
                }
            )
        )
        return gws

    asyncio.run(seed())
    gateways = asyncio.run(seed_gateway())
    app = api.h.app
    app.include_router(build_router(), prefix=PATH)
    app.state.admin_platform = PlatformAdminPlane(admin=admin, audit=lambda: None)
    app.state.gateway_plane = type("Plane", (), {"store": gateways})()
    app.dependency_overrides[get_ledger_store] = lambda: store
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    fake = FakeReader()
    if reader:
        setattr(app.state, STATE_ATTRIBUTE, fake)
    return World(api, cap, fake)


def _intents(world: World) -> list[Any]:
    return list(world.api.intents._docs.values())  # pyright: ignore[reportPrivateUsage]


def test_cutoff_crossed_drafts_one_intent_with_the_callers_identity_and_the_exact_diff() -> None:
    world = _world()
    response = world.propose()
    assert response.status_code == 201, response.text
    view = response.json()
    intent = view["intent"]
    assert intent["state"] == "drafted"
    assert intent["action_kind"] == "budget_cap_change"
    assert intent["target_version"] == VERSION
    ops = {(o["op"], o["path"]): o["value"] for o in intent["proposed_diff"]["operations"]}
    assert ops[("replace", "/limits/tokens_per_minute")] == 800
    assert ops[("replace", "/limits/token_quota")] == 40000
    assert ops[("replace", "/limits/quota_period")] == "month"
    assert ops[("test", "/counter_key")] == "subscription"
    assert [e["kind"] for e in intent["evidence"]] == ["cost_record"]
    assert "fin-monthly" in intent["evidence"][0]["ref"]
    checks = {c["check_id"]: c["status"] for c in intent["prerequisite_results"]}
    assert checks["budget_cutoff_crossed"] == "passed"
    stored = _intents(world)
    assert len(stored) == 1
    assert world.connector is not None and world.connector.forbidden_calls == []


def test_the_drafted_diff_is_accepted_by_the_real_cap_grammar() -> None:
    from neurosphere_connector_apim_gateway.cap import parse_cap_diff
    from neurosphere_contracts.actions.v1.action_intent import ProposedDiff

    world = _world()
    intent = world.propose().json()["intent"]
    parsed = parse_cap_diff(ProposedDiff.model_validate(intent["proposed_diff"]))
    assert parsed.limits.tokens_per_minute == 800
    assert parsed.limits.token_quota == 40000
    assert str(parsed.limits.token_quota_period).lower() == "monthly"
    assert parsed.named == {"tokens_per_minute", "token_quota", "quota_period"}


def test_a_replayed_idempotency_key_is_one_intent() -> None:
    world = _world()
    assert world.propose().status_code == 201
    again = world.propose()
    assert again.status_code == 200
    assert len(_intents(world)) == 1


def test_approval_needs_a_second_person_and_nothing_applies_before() -> None:
    world = _world()
    api = world.api
    view = world.propose().json()
    intent_id = view["intent"]["intent_id"]
    validated = api.step(ALICE, intent_id, "validate")
    assert validated.status_code == 200, validated.text
    presented = api.step(ALICE, intent_id, "confirmation").json()
    confirmed = api.step(
        ALICE,
        intent_id,
        "confirm",
        {"confirmation_hash": presented["intent"]["confirmation_hash"]},
    )
    assert confirmed.status_code == 200, confirmed.text
    state = confirmed.json()["intent"]["state"]
    assert state == "awaiting_approval"
    own = api.step(
        ALICE,
        intent_id,
        "decisions",
        {
            "decision": "approved",
            "reason": "checked the diff",
            "confirmation_hash": presented["intent"]["confirmation_hash"],
        },
    )
    assert own.status_code == 403
    assert problem(own)["reason"] == "self_approval_forbidden"
    assert api.get_intent(intent_id).json()["intent"]["state"] == "awaiting_approval"
    assert world.connector is not None and world.connector.forbidden_calls == []
    # A second person decides; even then the API only moves state, it never applies.
    other = api.step(
        BOB,
        intent_id,
        "decisions",
        {
            "decision": "approved",
            "reason": "checked the diff",
            "confirmation_hash": presented["intent"]["confirmation_hash"],
        },
    )
    assert other.status_code == 200, other.text
    assert world.connector.forbidden_calls == []


def test_the_target_version_is_rechecked_at_validation() -> None:
    world = _world()
    intent_id = world.propose().json()["intent"]["intent_id"]
    assert world.connector is not None
    world.connector.current_version = "etag-fragment-2"  # the gateway moved after the draft
    validated = world.api.step(ALICE, intent_id, "validate").json()
    assert validated["intent"]["state"] == "failed"
    checks = {c["check_id"]: c for c in validated["intent"]["prerequisite_results"]}
    assert checks["target_dry_run"]["status"] == "failed"


def test_below_the_cutoff_nothing_is_drafted() -> None:
    world = _world(spend="900.00")
    response = world.propose()
    assert response.status_code == 409
    assert problem(response)["reason"] == "cutoff_not_crossed"
    assert _intents(world) == []
    assert world.reader.calls == []


def _raise_body(key: str = "idem-2026-10-20-cap-raise-0001") -> dict[str, Any]:
    """A generic-route cap change that RAISES the limits (PRP-34's shipped capability)."""
    return {
        "action_kind": "budget_cap_change",
        "target": {"canonical_id": GRANT, "entity_type": "grant"},
        "target_version": VERSION,
        "proposed_diff": {
            "format": "json_patch",
            "operations": [
                {"op": "test", "path": "/counter_key", "value": "subscription"},
                {"op": "replace", "path": "/limits/tokens_per_minute", "value": 2000},
                {"op": "replace", "path": "/limits/token_quota", "value": 100000},
                {"op": "replace", "path": "/limits/quota_period", "value": "month"},
            ],
        },
        "evidence": [],
        "idempotency_key": key,
        "channel": "rest",
    }


def _approval_flow(world: World, intent_id: str) -> dict[str, Any]:
    api = world.api
    validated = api.step(ALICE, intent_id, "validate")
    assert validated.status_code == 200, validated.text
    assert validated.json()["intent"]["state"] == "validated"
    presented = api.step(ALICE, intent_id, "confirmation").json()
    bound = presented["intent"]["confirmation_hash"]
    confirmed = api.step(ALICE, intent_id, "confirm", {"confirmation_hash": bound}).json()
    assert confirmed["intent"]["state"] == "awaiting_approval"
    decided = api.step(
        BOB,
        intent_id,
        "decisions",
        {"decision": "approved", "reason": "checked the diff", "confirmation_hash": bound},
    )
    assert decided.status_code == 200, decided.text
    return decided.json()


def test_the_generic_route_still_drafts_a_cap_raise_through_approval_to_executing() -> None:
    world = _world()
    response = world.api.draft(ALICE, _raise_body())
    assert response.status_code == 201, response.text
    view = response.json()
    assert view["requires_approval"] is True and view["advisory"] is False
    assert view["intent"]["action_kind"] == "budget_cap_change"
    assert view["intent"]["prerequisite_results"] == []  # no cut-off evidence on this path
    decided = _approval_flow(world, view["intent"]["intent_id"])
    assert decided["intent"]["state"] == "executing"  # the executor worker takes it from here
    assert world.connector is not None and world.connector.forbidden_calls == []


def test_a_generic_draft_cannot_carry_the_cutoff_evidence() -> None:
    world = _world(spend="900.00")  # below the cut-off: the route itself would refuse
    forged = {
        "check_id": "budget_cutoff_crossed",
        "status": "passed",
        "detail": None,
        "evaluated_at": "2026-10-20T12:00:00Z",
        "evidence_ids": [],
    }
    for field in ("prerequisite_results", "prerequisites"):
        response = world.api.draft(ALICE, {**_raise_body(), field: [forged]})
        assert response.status_code == 422, response.text
    assert _intents(world) == []
    plain = world.api.draft(ALICE, _raise_body())
    assert plain.status_code == 201
    checks = {c["check_id"] for c in plain.json()["intent"]["prerequisite_results"]}
    assert "budget_cutoff_crossed" not in checks


def test_a_cap_cut_at_the_cutoff_can_afterwards_be_raised_through_the_generic_route() -> None:
    world = _world()
    cut = world.propose()
    assert cut.status_code == 201, cut.text
    cut_id = cut.json()["intent"]["intent_id"]
    assert cut.json()["intent"]["prerequisite_results"][0]["check_id"] == "budget_cutoff_crossed"
    assert _approval_flow(world, cut_id)["intent"]["state"] == "executing"
    raised = world.api.draft(ALICE, _raise_body("idem-2026-10-20-cap-restore-1"))
    assert raised.status_code == 201, raised.text
    assert raised.json()["intent"]["intent_id"] != cut_id
    restored = _approval_flow(world, raised.json()["intent"]["intent_id"])
    assert restored["intent"]["state"] == "executing"


def test_a_caller_without_action_propose_gets_403_and_a_denial_record() -> None:
    denials = _Denials()
    world = _world(denials=denials)
    for who in (CAROL, ERIN):
        response = world.propose(who)
        assert response.status_code == 403, (who, response.text)
    assert _intents(world) == []
    assert any(a.permission == "action.propose" for a in denials.attempts)


def test_a_caller_who_cannot_read_the_budget_gets_the_unknown_budget_answer() -> None:
    denials = _Denials()
    world = _world(denials=denials)
    hidden = world.api.h.client.post(
        f"{PATH}/ops-monthly/cutoff-proposal",
        json={
            "grant_id": GRANT,
            "reduction_percent": 20,
            "idempotency_key": "idem-2026-10-20-h-0001",
        },
        headers=world.api.h.auth(BOB),
    )
    unknown = world.api.h.client.post(
        f"{PATH}/no-such/cutoff-proposal",
        json={
            "grant_id": GRANT,
            "reduction_percent": 20,
            "idempotency_key": "idem-2026-10-20-x-0001",
        },
        headers=world.api.h.auth(ALICE),
    )
    assert hidden.status_code == unknown.status_code == 404
    assert problem(hidden)["reason"] == problem(unknown)["reason"] == "budget_not_found"
    assert _intents(world) == []
    assert any(a.domain_id == OPERATIONS for a in denials.attempts)


def test_no_token_is_401() -> None:
    assert _world().propose(None).status_code == 401


def test_a_grant_outside_the_domain_is_refused() -> None:
    world = _world()
    other = "commercial:contoso:catalog:grant:elsewhere"
    response = world.propose(grant_id=other)
    assert response.status_code == 422
    assert problem(response)["reason"] == "grant_not_in_domain"
    assert _intents(world) == []


def test_an_unbound_cap_reader_is_a_defined_409_never_a_guessed_version() -> None:
    world = _world(reader=False)
    response = world.propose()
    assert response.status_code == 409
    assert problem(response)["reason"] == "grant_cap_read_unavailable"
    assert _intents(world) == []


def test_percent_is_bounded_and_the_body_is_closed() -> None:
    world = _world()
    bads: tuple[dict[str, Any], ...] = (
        {"reduction_percent": 0},
        {"reduction_percent": 96},
        {"grant_id": "x"},
    )
    for bad in bads:
        assert world.propose(**bad).status_code == 422
    posted = world.api.h.client.post(
        f"{PATH}/fin-monthly/cutoff-proposal",
        json={
            "grant_id": GRANT,
            "reduction_percent": 20,
            "idempotency_key": "idem-2026-10-20-y-0001",
            "target_version": "x",
        },
        headers=world.api.h.auth(ALICE),
    )
    assert posted.status_code == 422


def test_without_a_write_connector_the_draft_is_advisory_and_cannot_be_applied() -> None:
    world = _world(connector=False)
    view = world.propose().json()
    assert view["advisory"] is True
    intent_id = view["intent"]["intent_id"]
    assert world.api.step(ALICE, intent_id, "validate").status_code == 200
    presented = world.api.step(ALICE, intent_id, "confirmation").json()
    confirm = world.api.step(
        ALICE,
        intent_id,
        "confirm",
        {"confirmation_hash": presented["intent"]["confirmation_hash"]},
    )
    assert confirm.status_code == 409
    assert problem(confirm)["reason"] == "advisory_connector"


@pytest.mark.parametrize(
    "package",
    [
        "packages/core/neurosphere_core/finops",
        "services/workers/neurosphere_workers/budget_eval",
    ],
)
def test_evaluator_and_worker_never_reach_the_action_service(package: str) -> None:
    root = Path(__file__).resolve().parents[4] / package
    offenders: list[str] = []
    for path in root.rglob("*.py"):
        if "tests" in path.relative_to(root).parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and "neurosphere_core.actions" in node.module
            ):
                offenders.append(f"{path.name}:{node.module}")
            elif isinstance(node, ast.Import):
                offenders += [
                    f"{path.name}:{a.name}"
                    for a in node.names
                    if "neurosphere_core.actions" in a.name
                ]
    assert offenders == []


class _Denials:
    def __init__(self) -> None:
        self.attempts: list[Any] = []

    async def record_denial(self, attempt: Any) -> None:
        self.attempts.append(attempt)
