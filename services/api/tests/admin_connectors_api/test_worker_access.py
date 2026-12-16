"""Issue #540: the ingestion worker's access to a connector's domains (GET, POST, DELETE)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FINANCE,
    OPERATIONS,
    TENANT,
)
from connectors_harness import (  # pyright: ignore[reportMissingImports]
    BASE,
    CONTROL_ONLY_ADMIN,
    CUSTOMER_ADMIN,
    DOMAIN,
    DOMAIN_ADMIN,
    WORKER_OBJECT_ID,
    ConnectorsWorld,
    configure_env,
    gateway_body,
)
from neurosphere_api.admin.sources.connectors import worker_access
from neurosphere_api.runtime.pseudonym import local_dev_pseudonym_key
from neurosphere_core.auth.scope import PrincipalPolicy, PrincipalPseudonymizer
from neurosphere_core.cloud import CloudName

WORKER = PrincipalPseudonymizer(local_dev_pseudonym_key()).principal_id(
    cloud=CloudName.COMMERCIAL,
    customer_id=CUSTOMER,
    tenant_id=TENANT,
    object_id=WORKER_OBJECT_ID,
    kind="service_principal",
)
ASSIGNMENT = "ingestion-worker-data-read"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_env(monkeypatch)
    monkeypatch.setenv("NS_WORKER_OBJECT_ID", WORKER_OBJECT_ID)


@pytest.fixture
def world() -> ConnectorsWorld:
    return ConnectorsWorld.build()


def _create(world: ConnectorsWorld, connector_id: str, *domains: str) -> None:
    """``gw-*`` ids are gateway pollers, anything else an Azure Monitor connector (one per kind)."""
    extra: dict[str, Any] = {}
    if not connector_id.startswith("gw-a"):
        extra = {
            "connector_kind": "azure_monitor_ai",
            "settings": {
                "workspace_ids": "11111111-2222-4333-8444-555555555555",
                "api_base_url": "https://api.example.test",
            },
        }
    response = world.composed.client().post(
        BASE,
        json=gateway_body(connector_id=connector_id, domain_ids=list(domains), **extra),
        headers=world.auth(CUSTOMER_ADMIN),
    )
    assert response.status_code == 201, response.text


def _call(world: ConnectorsWorld, method: str, connector_id: str, who: str = CUSTOMER_ADMIN) -> Any:
    return world.composed.client().request(
        method, f"{BASE}/{connector_id}/worker-access", headers=world.auth(who)
    )


def _worker_policy(world: ConnectorsWorld) -> PrincipalPolicy | None:
    return asyncio.run(world.policies.get_principal_policy(CUSTOMER, WORKER))


def _assignment(policy: PrincipalPolicy | None) -> Any:
    assert policy is not None
    return next((a for a in policy.role_assignments if a.assignment_id == ASSIGNMENT), None)


def test_report_says_the_worker_has_no_access_before_a_grant(world: ConnectorsWorld) -> None:
    _create(world, "gw-a", FINANCE)
    response = _call(world, "GET", "gw-a")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "connector_id": "gw-a",
        "worker_configured": True,
        "has_access": False,
        "can_grant": True,
        "domains": [{"domain_id": FINANCE, "has_access": False}],
        "retained_domains": [],
    }


def test_grant_writes_membership_and_a_viewer_assignment_and_is_audited(
    world: ConnectorsWorld,
) -> None:
    _create(world, "gw-a", FINANCE)
    response = _call(world, "POST", "gw-a")
    assert response.status_code == 200, response.text
    assert response.json()["has_access"] is True
    policy = _worker_policy(world)
    assert policy is not None and policy.domain_memberships == (FINANCE,)
    assignment = _assignment(policy)
    assert assignment.role.value == "viewer" and assignment.domain_ids == (FINANCE,)
    assert assignment.expires_at is None
    operations = {r.get("operation") for r in world.records()}
    assert {"policy.membership_add", "policy.role_assign"} <= operations
    assert _call(world, "GET", "gw-a").json()["has_access"] is True


def test_grant_twice_is_a_no_op(world: ConnectorsWorld) -> None:
    _create(world, "gw-a", FINANCE)
    assert _call(world, "POST", "gw-a").status_code == 200
    first = _worker_policy(world)
    records = len(world.records())
    again = _call(world, "POST", "gw-a")
    assert again.status_code == 200 and again.json()["has_access"] is True
    assert _worker_policy(world) == first
    assert len(world.records()) == records


def test_grant_extends_an_existing_worker_document_without_a_caller_etag(
    world: ConnectorsWorld,
) -> None:
    _create(world, "gw-a", FINANCE)
    _create(world, "gw-b", OPERATIONS)
    assert _call(world, "POST", "gw-a").status_code == 200
    second = _call(world, "POST", "gw-b")
    assert second.status_code == 200, second.text
    policy = _worker_policy(world)
    assert policy is not None
    assert set(policy.domain_memberships) == {FINANCE, OPERATIONS}
    assert set(_assignment(policy).domain_ids) == {FINANCE, OPERATIONS}


def test_grant_without_policy_manage_on_the_domains_is_403_with_a_reason(
    world: ConnectorsWorld,
) -> None:
    _create(world, "gw-a", FINANCE)
    response = _call(world, "POST", "gw-a", who=CONTROL_ONLY_ADMIN)
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "policy_manage_required"
    assert _worker_policy(world) is None
    report = _call(world, "GET", "gw-a", who=CONTROL_ONLY_ADMIN).json()
    assert report["can_grant"] is False


def test_a_domain_admin_without_customer_scope_never_reaches_the_grant(
    world: ConnectorsWorld,
) -> None:
    _create(world, "gw-a", FINANCE)
    response = _call(world, "POST", "gw-a", who=DOMAIN_ADMIN)
    assert response.status_code == 403
    assert response.json()["reason"] == "customer_scope_required"
    assert _worker_policy(world) is None


def test_grant_without_a_configured_worker_identity_is_409(
    world: ConnectorsWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NS_WORKER_OBJECT_ID")
    _create(world, "gw-a", FINANCE)
    response = _call(world, "POST", "gw-a")
    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "worker_identity_unconfigured"
    report = _call(world, "GET", "gw-a").json()
    assert report["worker_configured"] is False and report["has_access"] is False


def test_unknown_connector_is_404(world: ConnectorsWorld) -> None:
    assert _call(world, "GET", "nope").status_code == 404
    assert _call(world, "POST", "nope").status_code == 404


def test_revoke_removes_access_and_a_second_revoke_is_harmless(world: ConnectorsWorld) -> None:
    _create(world, "gw-a", FINANCE)
    _call(world, "POST", "gw-a")
    response = _call(world, "DELETE", "gw-a")
    assert response.status_code == 200, response.text
    assert response.json()["has_access"] is False
    policy = _worker_policy(world)
    assert policy is not None and policy.domain_memberships == ()
    assert policy.role_assignments == ()
    assert _call(world, "DELETE", "gw-a").status_code == 200


def test_revoke_keeps_domains_another_active_connector_still_names(
    world: ConnectorsWorld,
) -> None:
    _create(world, "gw-a", FINANCE, OPERATIONS)
    _create(world, "gw-b", OPERATIONS)
    _call(world, "POST", "gw-a")
    response = _call(world, "DELETE", "gw-a")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["retained_domains"] == [OPERATIONS]
    by_domain = {d["domain_id"]: d["has_access"] for d in body["domains"]}
    assert by_domain == {FINANCE: False, OPERATIONS: True}
    policy = _worker_policy(world)
    assert policy is not None and policy.domain_memberships == (OPERATIONS,)
    assert _assignment(policy).domain_ids == (OPERATIONS,)


def test_a_retired_connector_no_longer_counts_for_ref_counting(world: ConnectorsWorld) -> None:
    _create(world, "gw-a", FINANCE)
    _create(world, "gw-b", FINANCE)
    _call(world, "POST", "gw-a")
    client = world.composed.client()
    headers = world.auth(CUSTOMER_ADMIN)
    etag = client.get(f"{BASE}/gw-b", headers=headers).headers["etag"]
    retired = client.delete(f"{BASE}/gw-b", headers={**headers, "If-Match": etag})
    assert retired.status_code == 200, retired.text
    assert _call(world, "DELETE", "gw-a").json()["retained_domains"] == []
    policy = _worker_policy(world)
    assert policy is not None and policy.domain_memberships == ()


def test_grant_to_a_retired_connector_is_refused(world: ConnectorsWorld) -> None:
    _create(world, "gw-a", FINANCE)
    client = world.composed.client()
    headers = world.auth(CUSTOMER_ADMIN)
    etag = client.get(f"{BASE}/gw-a", headers=headers).headers["etag"]
    client.delete(f"{BASE}/gw-a", headers={**headers, "If-Match": etag})
    response = _call(world, "POST", "gw-a")
    assert response.status_code == 409 and response.json()["reason"] == "connector_retired"


def test_grant_on_a_domain_the_caller_does_not_manage_is_403(world: ConnectorsWorld) -> None:
    _create(world, "gw-a", DOMAIN)  # the customer admin manages the catalog domains only
    response = _call(world, "POST", "gw-a")
    assert response.status_code == 403
    assert response.json()["reason"] == "policy_manage_required"
    assert _worker_policy(world) is None


def test_revoke_without_policy_manage_on_the_domains_is_403_and_changes_nothing(
    world: ConnectorsWorld,
) -> None:
    _create(world, "gw-a", FINANCE)
    assert _call(world, "POST", "gw-a").status_code == 200
    before = _worker_policy(world)
    response = _call(world, "DELETE", "gw-a", who=CONTROL_ONLY_ADMIN)
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "policy_manage_required"
    assert _worker_policy(world) == before


def test_revoke_with_a_truncated_connector_list_fails_closed(
    world: ConnectorsWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    _create(world, "gw-a", FINANCE)
    _create(world, "gw-b", OPERATIONS)
    assert _call(world, "POST", "gw-a").status_code == 200
    before = _worker_policy(world)
    monkeypatch.setattr(worker_access, "_LIMIT", 2)  # two configs fill the page: may be truncated
    response = _call(world, "DELETE", "gw-a")
    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "connector_list_truncated"
    assert _worker_policy(world) == before


def test_grant_refuses_before_any_write_when_the_shared_assignment_spans_unmanaged_domains(
    world: ConnectorsWorld,
) -> None:
    _create(world, "gw-a", FINANCE)
    _create(world, "gw-b", OPERATIONS)
    assert _call(world, "POST", "gw-a").status_code == 200
    policy = _worker_policy(world)
    assert policy is not None
    # The shared assignment already names a domain the caller cannot manage (set by someone else).
    widened = tuple(
        a.model_copy(update={"domain_ids": (*a.domain_ids, DOMAIN)})
        if a.assignment_id == ASSIGNMENT
        else a
        for a in policy.role_assignments
    )
    world.policies.put_principal(
        policy.model_copy(
            update={
                "role_assignments": widened,
                "domain_memberships": (*policy.domain_memberships, DOMAIN),
            }
        )
    )
    before = _worker_policy(world)
    records = len(world.records())
    response = _call(world, "POST", "gw-b")
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "worker_assignment_spans_unmanaged_domains"
    assert _worker_policy(world) == before  # no membership was written either
    assert not any(r.get("operation") == "policy.membership_add" for r in world.records()[records:])
