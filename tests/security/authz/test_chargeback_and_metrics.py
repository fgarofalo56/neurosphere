"""ABAC negative suite and leak test for chargeback and product metrics (PRP-134 item 7).

The suite world serves the real router table, so ``/api/v1/finops/chargeback`` and
``/api/v1/metrics/product`` are mounted; this module installs an in-memory ledger, a usage store
and a stub matcher on each deployment's ``app.state``. Every route gets a deny case per dimension:

=========================  ===================================================================
Dimension                  Expected refusal
=========================  ===================================================================
no role                    403, denial recorded, nothing read
permission missing         403 for a viewer, auditor or admin where the route needs more; the
                           customer route needs customer-level ``config.manage``
wrong domain               403 for the operations steward on a finance path
wrong customer             401 for another tenant's token; 403 for another customer's domain
wrong cloud                403 for a Government domain on a Commercial deployment
expired assignment         403 once the assignment lapsed
=========================  ===================================================================

The permission is checked before anything is read: a refused caller gets the same 403 for the
real finance domain, an operations domain and a ghost domain, even when the ledger is not
configured. No cost center, amount or count of another domain or customer reaches an allowed
caller in a row, a total, a coverage figure or an unallocated bucket.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Final

import pytest
from neurosphere_api.copilot.models import CopilotStatus
from neurosphere_api.metrics.product import ProductMetricsPlane, configure_product_metrics
from neurosphere_api.metrics.product import service as metrics_service
from neurosphere_core.auth.scope import (
    PolicyRoleAssignment,
    PrincipalPolicy,
    Role,
    principal_document_id,
)
from neurosphere_core.auth.scope.policy_admin import InMemoryPolicyAdminRepository
from neurosphere_core.ledger import InMemoryLedgerStore, LedgerEntry, Observation
from neurosphere_core.ledger.fold import fold_entry
from neurosphere_core.product_metrics import InMemoryUsageStore, full_weeks_before, week_digest

from .test_admin_producers import (  # pyright: ignore[reportPrivateUsage]
    CONTOSO_CONTROL_OID,
    EXPIRED_ADMIN_OID,
    FABRIKAM_CONTROL_OID,
    _seed_control_admin,
    bearer_for,
    pid_of,
)
from .world import (
    AUDIENCE,
    Deployment,
    Who,
    World,
    at,
    dev_issuer,
    domain_id,
    run,
)

CHARGEBACK: Final = "/api/v1/finops/chargeback"
METRICS: Final = "/api/v1/metrics/product"
FIN: Final = "finance"
OPS: Final = "operations"
EXPIRES_IN: Final = 10.0
NOW: Final = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
WINDOW: Final = "from=2026-11-01&to=2026-11-30"
TTL: Final = 120 * 86_400
READ, EXPORT, CUSTOMER = "data.read", "data.export", "config.manage"


def _object_id(customer: str, label: str) -> str:
    import uuid

    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"neurosphere-chargeback-suite/{customer}/{label}"))


def _entry(
    customer: str, tag: str, domain: str, cost_center: str | None, amount: str
) -> LedgerEntry:
    obs = Observation(
        observation_kind="gateway",
        doc_id=hashlib.sha256(f"suite-{customer}-{tag}".encode()).hexdigest(),
        kind="estimated",
        amount=Decimal(amount),
        currency="USD",
        price_version_id="pv-1",
        observed_at=datetime(2026, 11, 10, 12, 0, tzinfo=UTC),
        cloud="commercial",
        source_id="src-1",
        domain_id=domain_id(customer, domain),
        cost_center=cost_center,
    )
    return fold_entry(customer, f"req-{tag}", "model_inference", [obs])


@dataclass
class Dep:
    dep: Deployment
    usage: InMemoryUsageStore

    def bearer(self, who: Who) -> dict[str, str]:
        return self.dep.bearer(who)

    def bearer_extra(self, label: str, *, customer: str | None = None) -> dict[str, str]:
        issuer = customer or self.dep.customer
        token = dev_issuer(issuer).mint(
            audience=AUDIENCE, object_id=_object_id(issuer, label), now=self.dep.clock.now
        )
        return {"Authorization": f"Bearer {token}"}

    def call(self, path: str, headers: dict[str, str]) -> Any:
        return self.dep.client.get(path, headers=headers)

    def denials(self) -> int:
        return sum(1 for r in self.dep.audit_records() if r.kind == "denied")


class _Matcher:
    async def metrics(self, scope: Any, domain: str, since: datetime, until: datetime) -> Any:
        return SimpleNamespace(accepts=2, rejects=1)


def _install(world: World, customer: str, marker: str) -> Dep:
    dep = world[customer]
    ledger = InMemoryLedgerStore()
    entries = [
        _entry(customer, "a", FIN, f"cc-{marker}-fin", "2.00"),
        _entry(customer, "b", FIN, None, "1.00"),
        _entry(customer, "c", OPS, f"cc-{marker}-ops-secret", "900.00"),
        _entry(customer, "d", OPS, None, "800.00"),
    ]

    async def put() -> None:
        for e in entries:
            assert await ledger.write_entry(e, None)

    run(put())
    dep.app.state.ledger_store = ledger
    usage = InMemoryUsageStore()
    configure_product_metrics(
        dep.app,
        ProductMetricsPlane(usage=usage, reason=None, data_origin="real", clock=lambda: NOW),
    )
    dep.app.state.agent_matcher = _Matcher()
    dep.app.state.identity_admin = SimpleNamespace(
        policy_admin=InMemoryPolicyAdminRepository(dep.repo)
    )
    return Dep(dep=dep, usage=usage)


def _fill_usage(d: Dep, per_week: list[int]) -> None:
    async def fill() -> None:
        for week, users in zip(full_weeks_before(NOW, len(per_week)), per_week, strict=True):
            for i in range(users):
                digest = week_digest(d.dep.customer, week, f"suite-user-{week}-{i}")
                await d.usage.record_active_user(d.dep.customer, week, digest, ttl_seconds=TTL)
            for i in range(5):
                await d.usage.record_turn(
                    d.dep.customer, week, f"{week}-{i}", "done", 100 + i, ttl_seconds=TTL
                )

    run(fill())


def _seed_extras(world: World, customer: str) -> None:
    dep = world[customer]
    fin = domain_id(customer, FIN)
    principal = pid_of(_object_id(customer, "no-role"), customer)
    dep.repo.put_principal(
        PrincipalPolicy(
            id=principal_document_id(principal),
            customer_id=customer,
            principal_id=principal,
            domain_memberships=(fin,),
            role_assignments=(),
        )
    )
    expired = pid_of(_object_id(customer, "expired-analyst"), customer)
    dep.repo.put_principal(
        PrincipalPolicy(
            id=principal_document_id(expired),
            customer_id=customer,
            principal_id=expired,
            domain_memberships=(fin,),
            role_assignments=(
                PolicyRoleAssignment(
                    assignment_id="ra-chargeback-expired",
                    role=Role.ANALYST,
                    domain_ids=(fin,),
                    expires_at=at(EXPIRES_IN),
                ),
            ),
        )
    )
    if customer == "contoso":
        _seed_control_admin(dep, CONTOSO_CONTROL_OID, expires_in=7 * 24 * 3600)
        _seed_control_admin(dep, EXPIRED_ADMIN_OID, expires_in=EXPIRES_IN)
    else:
        _seed_control_admin(dep, FABRIKAM_CONTROL_OID, expires_in=7 * 24 * 3600)


@pytest.fixture
def suite(world: World, monkeypatch: pytest.MonkeyPatch) -> dict[str, Dep]:
    monkeypatch.setattr(
        metrics_service, "read_copilot_status", lambda request: CopilotStatus(state="ready")
    )
    out: dict[str, Dep] = {}
    for customer, marker in (("contoso", "c"), ("fabrikam", "f")):
        _seed_extras(world, customer)
        out[customer] = _install(world, customer, marker)
    return out


@dataclass(frozen=True)
class Route:
    name: str
    template: str
    needs: str

    def path(self, customer: str, domain: str) -> str:
        return self.template.format(domain=domain_id(customer, domain)) + (
            f"?{WINDOW}" if "chargeback" in self.template else ""
        )


DOMAIN_ROUTES: Final = (
    Route("chargeback read", CHARGEBACK + "/domains/{domain}/cost-centers", READ),
    Route("chargeback export", CHARGEBACK + "/domains/{domain}/cost-centers/export", EXPORT),
    Route("metrics domain", METRICS + "/domains/{domain}", READ),
)
IDS: Final = [r.name for r in DOMAIN_ROUTES]
LACKING: Final = {
    READ: [Role.SECURITY_AUDITOR],
    EXPORT: [Role.VIEWER, Role.SECURITY_AUDITOR, Role.ADMIN],
}
CASES: Final = [(r, role) for r in DOMAIN_ROUTES for role in LACKING[r.needs]]
CUSTOMER_PATH: Final = METRICS + "/customer"


def _refused(
    d: Dep, route: Route, headers: dict[str, str], domain: str, customer: str = "contoso"
) -> tuple[Any, int]:
    before = d.denials()
    response = d.call(route.path(customer, domain), headers)
    return response, d.denials() - before


@pytest.mark.parametrize("route", DOMAIN_ROUTES, ids=IDS)
def test_no_role_is_denied_and_recorded(suite: dict[str, Dep], route: Route) -> None:
    d = suite["contoso"]
    response, denials = _refused(d, route, d.bearer_extra("no-role"), FIN)
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize(("route", "role"), CASES, ids=[f"{r.name} {x.value}" for r, x in CASES])
def test_a_role_without_the_permission_is_denied_and_recorded(
    suite: dict[str, Dep], route: Route, role: Role
) -> None:
    d = suite["contoso"]
    response, denials = _refused(d, route, d.bearer(Who("contoso", FIN, role)), FIN)
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", DOMAIN_ROUTES, ids=IDS)
def test_wrong_domain_is_denied(suite: dict[str, Dep], route: Route) -> None:
    d = suite["contoso"]
    ops_analyst = d.bearer(Who("contoso", OPS, Role.ANALYST))
    response, denials = _refused(d, route, ops_analyst, FIN)
    assert response.status_code == 403, response.text
    assert denials >= 1


@pytest.mark.parametrize("route", DOMAIN_ROUTES, ids=IDS)
def test_wrong_customer_is_denied(suite: dict[str, Dep], route: Route) -> None:
    d = suite["contoso"]
    foreign = d.bearer_extra("no-role", customer="fabrikam")
    response, _ = _refused(d, route, foreign, FIN)
    assert response.status_code == 401, response.text
    analyst = d.bearer(Who("contoso", FIN, Role.ANALYST))
    response, _ = _refused(d, route, analyst, FIN, customer="fabrikam")
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("route", DOMAIN_ROUTES, ids=IDS)
def test_wrong_cloud_is_denied(suite: dict[str, Dep], route: Route) -> None:
    d = suite["contoso"]
    analyst = d.bearer(Who("contoso", FIN, Role.ANALYST))
    path = route.path("contoso", FIN).replace("commercial:", "government:")
    assert d.call(path, analyst).status_code == 403


@pytest.mark.parametrize("route", DOMAIN_ROUTES, ids=IDS)
def test_expired_assignment_is_denied(suite: dict[str, Dep], route: Route) -> None:
    d = suite["contoso"]
    d.dep.clock.advance(EXPIRES_IN + 1)
    response, _ = _refused(d, route, d.bearer_extra("expired-analyst"), FIN)
    assert response.status_code == 403, response.text


@pytest.mark.parametrize("route", DOMAIN_ROUTES, ids=IDS)
def test_a_refused_caller_cannot_tell_a_real_domain_from_a_ghost(
    suite: dict[str, Dep], route: Route
) -> None:
    d = suite["contoso"]
    ops_analyst = d.bearer(Who("contoso", OPS, Role.ANALYST))
    paths = [route.path("contoso", name) for name in (FIN, "ghost-domain")]
    assert {d.call(p, ops_analyst).status_code for p in paths} == {403}


@pytest.mark.parametrize(
    "route", DOMAIN_ROUTES[:2], ids=IDS[:2]
)  # the metrics route reads no ledger
def test_denial_precedes_an_unconfigured_ledger(suite: dict[str, Dep], route: Route) -> None:
    d = suite["contoso"]
    d.dep.app.state.ledger_store = None
    refused = d.call(
        route.path("contoso", FIN), d.bearer(Who("contoso", FIN, LACKING[route.needs][0]))
    )
    assert refused.status_code == 403, refused.text
    allowed = d.call(route.path("contoso", FIN), d.bearer(Who("contoso", FIN, Role.ANALYST)))
    assert allowed.status_code == 503 and allowed.json()["reason"] == "ledger_unconfigured"


# -- no cross-domain or cross-customer cost ---------------------------------------------------


def test_an_allowed_reader_sees_only_the_domains_own_cost(suite: dict[str, Dep]) -> None:
    d = suite["contoso"]
    analyst = d.bearer(Who("contoso", FIN, Role.ANALYST))
    for route in DOMAIN_ROUTES[:2]:
        response = d.call(route.path("contoso", FIN), analyst)
        assert response.status_code == 200, response.text
        text = response.text
        for leaked in ("cc-c-ops-secret", "cc-f-", "900.0", "800.0"):
            assert leaked not in text, (route.name, leaked)
    body = d.call(DOMAIN_ROUTES[0].path("contoso", FIN), analyst).json()
    assert [r["cost_center"] for r in body["rows"] if not r["unallocated"]] == ["cc-c-fin"]
    assert body["totals"]["entry_count"] == 2
    assert body["allocation_coverage"] == round(2 / 3, 6)


def test_the_other_customer_gets_its_own_numbers(suite: dict[str, Dep]) -> None:
    fab = suite["fabrikam"]
    steward = fab.bearer(Who("fabrikam", FIN, Role.ANALYST))
    body = fab.call(DOMAIN_ROUTES[0].path("fabrikam", FIN), steward).json()
    names = [r["cost_center"] for r in body["rows"] if not r["unallocated"]]
    assert names == ["cc-f-fin"] and "cc-c-" not in json.dumps(body)


def test_a_customer_or_domain_query_parameter_changes_nothing(suite: dict[str, Dep]) -> None:
    d = suite["contoso"]
    analyst = d.bearer(Who("contoso", FIN, Role.ANALYST))
    base = d.call(DOMAIN_ROUTES[0].path("contoso", FIN), analyst).json()
    spoof = d.call(
        DOMAIN_ROUTES[0].path("contoso", FIN)
        + "&customer_id=fabrikam&domain_id="
        + domain_id("contoso", OPS),
        analyst,
    ).json()
    drop = {"generated_at"}
    assert {k: v for k, v in base.items() if k not in drop} == {
        k: v for k, v in spoof.items() if k not in drop
    }


def test_chargeback_export_audit_record_carries_no_amount(suite: dict[str, Dep]) -> None:
    d = suite["contoso"]
    response = d.call(
        DOMAIN_ROUTES[1].path("contoso", FIN), d.bearer(Who("contoso", FIN, Role.ANALYST))
    )
    assert response.status_code == 200, response.text
    records = [r for r in d.dep.audit_records() if str(r.operation) == "finops.chargeback_export"]
    assert len(records) == 1
    text = json.dumps(records[0].model_dump(mode="json"))
    for leaked in ("2.00", "1.00", "cc-c-fin"):
        assert leaked not in text
    assert hashlib.sha256(response.content).hexdigest() == response.headers["x-content-sha256"]


# -- the customer-level usage route -----------------------------------------------------------

CONTROL_ROUTE: Final = Route("metrics customer", CUSTOMER_PATH, CUSTOMER)
NON_ADMINS: Final = [Role.VIEWER, Role.ANALYST, Role.DOMAIN_STEWARD, Role.SECURITY_AUDITOR]


def test_the_customer_route_refuses_anonymous(suite: dict[str, Dep]) -> None:
    d = suite["contoso"]
    assert d.call(CUSTOMER_PATH, {}).status_code == 401
    assert d.call(CUSTOMER_PATH, {"Authorization": "Bearer not-a-token"}).status_code == 401


@pytest.mark.parametrize("role", NON_ADMINS, ids=lambda r: r.value)
def test_the_customer_route_needs_config_manage(suite: dict[str, Dep], role: Role) -> None:
    d = suite["contoso"]
    _fill_usage(d, [6, 6])
    before = d.denials()
    response = d.call(CUSTOMER_PATH, d.bearer(Who("contoso", FIN, role)))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "permission_missing"
    assert d.denials() == before + 1
    assert "numerator" not in response.text


@pytest.mark.parametrize("domain", [FIN, OPS])
def test_a_domain_admin_is_not_a_customer_admin(suite: dict[str, Dep], domain: str) -> None:
    d = suite["contoso"]
    _fill_usage(d, [6])
    before = len(d.dep.recorder.attempts)
    response = d.call(CUSTOMER_PATH, d.bearer(Who("contoso", domain, Role.ADMIN)))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "customer_scope_required"
    assert len(d.dep.recorder.attempts) == before + 1  # the route denial recorder keeps it


def test_an_expired_customer_admin_is_refused(suite: dict[str, Dep]) -> None:
    d = suite["contoso"]
    d.dep.clock.advance(EXPIRES_IN + 1)
    response = d.call(CUSTOMER_PATH, bearer_for(d.dep, EXPIRED_ADMIN_OID))
    assert response.status_code == 403, response.text


def test_the_customer_admin_sees_only_its_own_customers_usage(suite: dict[str, Dep]) -> None:
    contoso, fabrikam = suite["contoso"], suite["fabrikam"]
    _fill_usage(contoso, [7, 4])
    _fill_usage(fabrikam, [3, 3])
    mine = contoso.call(CUSTOMER_PATH, bearer_for(contoso.dep, CONTOSO_CONTROL_OID))
    theirs = fabrikam.call(CUSTOMER_PATH, bearer_for(fabrikam.dep, FABRIKAM_CONTROL_OID))
    assert mine.status_code == theirs.status_code == 200, (mine.text, theirs.text)
    wau_mine = next(b for b in mine.json()["blocks"] if b["key"] == "copilot_weekly_active_users")
    wau_theirs = next(
        b for b in theirs.json()["blocks"] if b["key"] == "copilot_weekly_active_users"
    )
    assert wau_mine["numerator"] == 7 and wau_theirs["numerator"] == 3


def test_a_refused_caller_gets_403_even_when_the_plane_is_missing(suite: dict[str, Dep]) -> None:
    d = suite["contoso"]
    del d.dep.app.state.product_metrics
    refused = d.call(CUSTOMER_PATH, d.bearer(Who("contoso", FIN, Role.ANALYST)))
    assert refused.status_code == 403
    admin = d.call(CUSTOMER_PATH, bearer_for(d.dep, CONTOSO_CONTROL_OID))
    assert admin.status_code == 200  # no 503: the blocks say why they cannot be measured
    assert {b["reason"] for b in admin.json()["blocks"]} == {"product_metrics_unconfigured"}


def test_every_route_of_the_two_prefixes_has_a_case(suite: dict[str, Dep]) -> None:
    schema = suite["contoso"].dep.app.openapi()["paths"]
    served = sorted(p for p in schema if p.startswith((CHARGEBACK, METRICS)))
    templates = sorted(
        r.template.replace("{domain}", "{domain}") for r in (*DOMAIN_ROUTES, CONTROL_ROUTE)
    )
    assert served == templates
