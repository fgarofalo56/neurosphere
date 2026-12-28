"""Issue #730: the first start writes the deployment owner's policy-store row, once."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    POLICY_VERSION,
    T0,
)
from neurosphere_api.admin.identity.bootstrap import (
    ASSIGNMENT_ADMIN,
    ASSIGNMENT_STEWARD,
    BOOTSTRAP_OPERATION,
    ROW_LIFETIME,
    marker_id,
)
from neurosphere_api.hitl import RecheckerReviewerAuthorizer
from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_core.auth.revocation import is_canonical_principal_id
from neurosphere_core.auth.scope import PolicyHead
from neurosphere_core.auth.scope.policy_admin import empty_principal_policy
from neurosphere_core.errors import DependencyTransientError, ForbiddenError
from neurosphere_core.hitl import (
    DecisionLog,
    HitlService,
    InMemoryDecisionStore,
    InMemoryHitlStore,
    ReviewPolicyRegistry,
)

from .bootstrap_world import (
    CONTROL,
    FINANCE,
    IDENTITY,
    OWNER,
    SALES,
    SECOND,
    Deployment,
    Provider,
    configure,
)

BOTH = pytest.mark.parametrize("kind", ["entra", "oidc"])
NOW = datetime.fromtimestamp(T0, UTC)
CONFIRMATION = "sha256:" + "ab" * 32


def _deployment(kind: Provider, *domains: str) -> Deployment:
    deployment = Deployment(kind)
    for domain in domains:
        asyncio.run(deployment.register(domain))
    return deployment


def _restart(deployment: Deployment) -> None:
    with deployment.start():
        pass


def _assignments(deployment: Deployment) -> dict[str, tuple[str, tuple[str, ...]]]:
    row = deployment.row()
    assert row is not None
    return {a.assignment_id: (a.role.value, a.domain_ids) for a in row.role_assignments}


# ------------------------------------------------------------------------------------ the row


@BOTH
def test_the_first_start_writes_a_scoped_and_expiring_row(
    monkeypatch: pytest.MonkeyPatch, kind: Provider
) -> None:
    configure(monkeypatch, kind)
    deployment = _deployment(kind, FINANCE, SALES)
    _restart(deployment)
    assert _assignments(deployment) == {
        ASSIGNMENT_ADMIN: ("admin", (CONTROL, FINANCE, SALES)),
        ASSIGNMENT_STEWARD: ("domain_steward", (FINANCE, SALES)),
    }
    row = deployment.row()
    assert row is not None
    assert row.domain_memberships == tuple(sorted((CONTROL, FINANCE, SALES)))
    assert {a.expires_at for a in row.role_assignments} == {NOW + ROW_LIFETIME}
    assert row.grants == ()
    assert set(deployment.rows()) == {deployment.owner, marker_id(deployment.owner)}


@BOTH
def test_with_no_registered_domain_the_row_names_the_control_domain_only(
    monkeypatch: pytest.MonkeyPatch, kind: Provider
) -> None:
    configure(monkeypatch, kind)
    deployment = _deployment(kind)
    _restart(deployment)
    assert _assignments(deployment) == {ASSIGNMENT_ADMIN: ("admin", (CONTROL,))}


def test_oidc_owner_domains_are_named_before_they_are_registered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure(monkeypatch, "oidc", NS_AUTH_OIDC_OWNER_DOMAINS=f"{FINANCE}, {SALES}")
    deployment = _deployment("oidc", FINANCE)
    _restart(deployment)
    assert _assignments(deployment)[ASSIGNMENT_STEWARD] == ("domain_steward", (FINANCE, SALES))


@BOTH
def test_the_row_is_audited_on_every_domain_it_names(
    monkeypatch: pytest.MonkeyPatch, kind: Provider, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    configure(monkeypatch, kind)
    deployment = _deployment(kind, FINANCE)
    _restart(deployment)
    chains = deployment.chains()
    assert len(chains) == 2
    for records in chains.values():
        assert [(r["kind"], r["operation"]) for r in records] == [
            ("before", BOOTSTRAP_OPERATION),
            ("after", BOOTSTRAP_OPERATION),
        ]
        before, after = records
        for record in records:
            assert record["actor"]["principal_pseudonym"] == "first-admin-bootstrap"
            assert record["subject"]["target"]["canonical_id"] == deployment.owner
        assert before["subject"]["state_digest"] != after["subject"]["state_digest"]
        assert after["outcome"] == {"result": "succeeded", "verified": True, "detail": None}
    pseudonym = deployment.owner.rsplit(":", 1)[-1]
    assert OWNER[kind].lower() not in caplog.text.lower()
    assert pseudonym not in caplog.text
    assert OWNER[kind].lower() not in repr(chains).lower()


# --------------------------------------------------------------------------- once, and only once


@BOTH
def test_later_starts_change_nothing(monkeypatch: pytest.MonkeyPatch, kind: Provider) -> None:
    configure(monkeypatch, kind)
    deployment = _deployment(kind, FINANCE)
    _restart(deployment)
    rows, chains, writes = deployment.rows(), deployment.chains(), deployment.store.writes
    asyncio.run(deployment.register(SALES))  # a later domain does not widen the row
    deployment.clock.advance(ROW_LIFETIME.total_seconds() + 1)  # an expired row is not renewed
    _restart(deployment)
    assert (deployment.rows(), deployment.chains()) == (rows, chains)
    assert deployment.store.writes == writes


@BOTH
@pytest.mark.parametrize("removal", ["emptied", "deleted"])
def test_a_removed_row_is_not_resurrected(
    monkeypatch: pytest.MonkeyPatch, kind: Provider, removal: str
) -> None:
    configure(monkeypatch, kind)
    deployment = _deployment(kind, FINANCE)
    _restart(deployment)
    if removal == "emptied":  # what the admin routes leave behind
        deployment.policies.put_principal(empty_principal_policy(CUSTOMER, deployment.owner))
    else:
        deployment.policies.remove_principal(CUSTOMER, deployment.owner)
    left = deployment.row()
    _restart(deployment)
    assert deployment.row() == left


@BOTH
def test_an_existing_row_is_never_widened(monkeypatch: pytest.MonkeyPatch, kind: Provider) -> None:
    configure(monkeypatch, kind)
    deployment = _deployment(kind, FINANCE)
    existing = empty_principal_policy(CUSTOMER, deployment.owner)
    deployment.policies.put_head(PolicyHead(customer_id=CUSTOMER, policy_version=POLICY_VERSION))
    deployment.policies.put_principal(existing)
    _restart(deployment)
    assert deployment.row() == existing
    ((record,),) = deployment.chains().values()
    assert record["outcome"]["detail"] == "row_exists"
    # The skip counts as the one run: deleting that row does not bring a new one.
    deployment.policies.remove_principal(CUSTOMER, deployment.owner)
    _restart(deployment)
    assert deployment.row() is None


@BOTH
def test_a_revoked_owner_gets_no_row(monkeypatch: pytest.MonkeyPatch, kind: Provider) -> None:
    configure(monkeypatch, kind)
    deployment = _deployment(kind, FINANCE)
    original = deployment.revocations.get

    async def revoked(principal_id: str) -> Any:
        return object() if principal_id == deployment.owner else await original(principal_id)

    monkeypatch.setattr(deployment.revocations, "get", revoked)
    _restart(deployment)
    monkeypatch.setattr(deployment.revocations, "get", original)
    _restart(deployment)
    assert set(deployment.rows()) == {marker_id(deployment.owner)}


class _MeetAtTheWrite:
    """Both replicas pass the existence checks before either writes the row."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self._barrier = asyncio.Barrier(2)
        self._waiting = 2

    async def get_with_etag(self, customer_id: str, principal_id: str) -> Any:
        return await self._inner.get_with_etag(customer_id, principal_id)

    async def list_principals(self, customer_id: str, *, limit: int = 200) -> Any:
        return await self._inner.list_principals(customer_id, limit=limit)

    async def put_principal_policy(self, policy: Any, *, if_match: str | None) -> str:
        if self._waiting:
            self._waiting -= 1
            await self._barrier.wait()
        return await self._inner.put_principal_policy(policy, if_match=if_match)


@BOTH
async def test_two_replicas_that_start_together_write_one_row(
    monkeypatch: pytest.MonkeyPatch, kind: Provider
) -> None:
    configure(monkeypatch, kind)
    deployment = Deployment(kind)
    await deployment.register(FINANCE)
    inner = deployment.store
    deployment.store = _MeetAtTheWrite(inner)
    replicas = [deployment.compose() for _ in range(2)]
    async with asyncio.timeout(20):
        lifespans = [r.app.router.lifespan_context(r.app) for r in replicas]
        await asyncio.gather(*(ctx.__aenter__() for ctx in lifespans))
        startups = [t for t in asyncio.all_tasks() if t.get_name() == "ns-composition-startup"]
        await asyncio.gather(*startups)
        await asyncio.gather(*(ctx.__aexit__(None, None, None) for ctx in lifespans))
    assert set(deployment.rows()) == {deployment.owner, marker_id(deployment.owner)}
    assert inner.writes == 2  # one row, one marker
    for records in deployment.chains().values():
        results = [r["outcome"]["result"] for r in records if r["kind"] == "after"]
        assert sorted(results) == ["failed", "succeeded"]


# ----------------------------------------------------------------------------------- fail closed


@pytest.mark.parametrize("subject", [None, "", "  "])
def test_oidc_without_an_owner_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, subject: str | None
) -> None:
    configure(monkeypatch, "oidc", NS_AUTH_OIDC_OWNER_SUBJECT=subject)
    deployment = _deployment("oidc", FINANCE)
    _restart(deployment)
    assert (deployment.rows(), deployment.chains()) == ({}, {})


@pytest.mark.parametrize(
    ("name", "value", "reason"),
    [
        ("NS_AUTH_OIDC_OWNER_SUBJECT", "s" * 129, "oidc_owner_subject_invalid"),
        ("NS_AUTH_OIDC_OWNER_SUBJECT", "two\nlines", "oidc_owner_subject_invalid"),
        ("NS_AUTH_OIDC_OWNER_DOMAINS", "finance", "oidc_owner_domains_invalid"),
        ("NS_AUTH_OIDC_OWNER_DOMAINS", "*", "oidc_owner_domains_invalid"),
    ],
)
def test_a_malformed_oidc_owner_fails_authz(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, reason: str
) -> None:
    configure(monkeypatch, "oidc", **{name: value})
    deployment = _deployment("oidc", FINANCE)
    status = deployment.compose().registry.get("authz")
    assert (status.state, status.reason) == ("failed", reason)
    _restart(deployment)
    assert deployment.rows() == {}


@pytest.mark.parametrize(
    "domain", ["commercial:fabrikam:catalog:domain:finance", CONTROL], ids=["foreign", "control"]
)
def test_owner_domains_must_be_ordinary_domains_of_the_deployment(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, domain: str
) -> None:
    configure(monkeypatch, "oidc", NS_AUTH_OIDC_OWNER_DOMAINS=domain)
    deployment = _deployment("oidc", FINANCE)
    _restart(deployment)
    assert deployment.rows() == {}
    assert "oidc_owner_domains_invalid" in caplog.text
    assert domain not in caplog.text


@BOTH
@pytest.mark.parametrize("outage", ["audit", "domains", "store"])
def test_an_outage_writes_nothing_and_the_next_start_tries_again(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    kind: Provider,
    outage: str,
) -> None:
    configure(monkeypatch, kind)
    deployment = _deployment(kind, FINANCE)
    audit = deployment.audit

    async def down(*_: Any, **__: Any) -> Any:
        raise DependencyTransientError("down", reason="canary_outage")

    with monkeypatch.context() as broken:
        if outage == "audit":
            deployment.audit = None
        elif outage == "domains":
            broken.setattr(deployment.domains, "list_by_kind", down)
        else:
            deployment.store.fail_with(DependencyTransientError("down", reason="canary_outage"))
        _restart(deployment)
    assert deployment.rows() == {}
    assert "first administrator bootstrap failed" in caplog.text
    deployment.audit = audit
    deployment.store.fail_with(None)
    _restart(deployment)
    assert deployment.row() is not None


# ------------------------------------------------------------------ nobody else, and not on request


@BOTH
def test_a_non_owner_gains_nothing_and_no_request_triggers_it(
    monkeypatch: pytest.MonkeyPatch, kind: Provider
) -> None:
    configure(monkeypatch, kind)
    deployment = _deployment(kind, FINANCE)
    claims: dict[str, Any] = {"roles": ["Admin", "admin"], "groups": ["ns-admins"]}
    if kind == "entra":
        claims = {"roles": ["Admin", "admin"]}
    with deployment.start() as client:
        # Undo the bootstrap while the API runs: whatever people send now, nothing comes back.
        for principal_id in list(deployment.rows()):
            deployment.policies.remove_principal(CUSTOMER, principal_id)
        for subject in (SECOND[kind], OWNER[kind]):
            headers = deployment.bearer(subject, **claims)
            client.get("/api/v1/me/access", headers=headers)
            client.get(f"{IDENTITY}/principals", headers=headers)
        denied = client.get(f"{IDENTITY}/principals", headers=deployment.bearer(SECOND[kind]))
        assert denied.status_code == 403
    assert deployment.rows() == {}


def test_the_marker_is_no_principal_a_route_accepts() -> None:
    owner = Deployment("oidc").owner
    assert is_canonical_principal_id(owner)
    assert not is_canonical_principal_id(marker_id(owner))


# --------------------------------------------------------- the owner works, and brings the second


def _put(client: Any, headers: dict[str, str], path: str, body: dict[str, Any], etag: str | None):
    sent = {**headers, **({} if etag is None else {"If-Match": etag})}
    response = client.put(f"{IDENTITY}/principals/{path}", json=body, headers=sent)
    assert response.status_code == 200, response.text
    return response.headers["ETag"]


def _add_steward(
    client: Any, headers: dict[str, str], target: str, assignment: str, etag: str | None = None
) -> str:
    member = {
        "schema_version": "1.0.0",
        "op": "add",
        "principal_id": target,
        "domain_id": FINANCE,
        "reason": "second_person",
    }
    etag = _put(client, headers, f"{target}/domain-memberships/{FINANCE}", member, etag)
    role = {
        "schema_version": "1.0.0",
        "op": "assign",
        "principal_id": target,
        "assignment_id": assignment,
        "role": "domain_steward",
        "domain_ids": [FINANCE],
        "reason": "second_person",
    }
    return _put(client, headers, f"{target}/role-assignments/{assignment}", role, etag)


async def _decide(deployment: Deployment, *, maker: str, reviewer: str) -> str:
    """One maker-checker item over the policy-store reviewer check; the state it ends in."""
    assert deployment.audit is not None

    def actor(principal_id: str) -> Actor:
        name = principal_id.rsplit(":", 1)[-1]
        return Actor(principal_pseudonym=name, principal_kind="user", on_behalf_of=None)

    store = InMemoryHitlStore()
    service = HitlService(
        store,
        DecisionLog(deployment.audit, InMemoryDecisionStore()),
        deployment.audit,
        ReviewPolicyRegistry(),
        RecheckerReviewerAuthorizer(deployment.rechecker()),
    )
    item = await service.open_item(
        kind="maker_checker",
        customer_id=CUSTOMER,
        domain_id=FINANCE,
        subject_ref=f"commercial:{CUSTOMER}:foundry:model_deployment:chat",
        now=NOW,
        correlation_id="corr-open-1",
        action_kind="model_deployment_swap",
        intent_id="00000000-0000-4000-8000-000000000001",
        confirmation_hash=CONFIRMATION,
        maker_principal_id=maker,
        maker=actor(maker),
    )
    await service.decide(
        item.item_id,
        reviewer,
        actor(reviewer),
        "approved",
        "checked the diff",
        CONFIRMATION,
        NOW + timedelta(minutes=1),
        "corr-decide-1",
        scope_hash=CONFIRMATION,
    )
    decided = await store.get(item.item_id)
    assert decided is not None
    return decided.state_name


@BOTH
def test_owner_and_second_person_are_maker_and_approver_but_never_both(
    monkeypatch: pytest.MonkeyPatch, kind: Provider
) -> None:
    configure(monkeypatch, kind)
    deployment = _deployment(kind, FINANCE)
    owner, second = deployment.owner, deployment.second
    with deployment.start() as client:
        headers = deployment.bearer(OWNER[kind])
        access = client.get("/api/v1/me/access", headers=headers)
        assert access.status_code == 200, access.text
        assert {"admin", "domain_steward"} <= {
            r["role"] for r in access.json()["roles"] if r["source"] == "policy_store"
        }
        _add_steward(client, headers, second, "second-steward")
        # The rule the bootstrap exists because of still holds for the owner.
        own = client.delete(
            f"{IDENTITY}/principals/{owner}/role-assignments/{ASSIGNMENT_ADMIN}?reason=x",
            headers={**headers, "If-Match": '"x"'},
        )
        assert (own.status_code, own.json()["reason"]) == (403, "self_modification_forbidden")

    async def check() -> None:
        rechecker = deployment.rechecker()
        for who in (owner, second):
            for permission in ("action.propose", "action.execute", "action.approve"):
                assert await rechecker.check(who, CUSTOMER, FINANCE, permission), permission
            assert not await rechecker.check(who, CUSTOMER, CONTROL, "action.approve")
        assert await _decide(deployment, maker=owner, reviewer=second) == "approved"
        assert await _decide(deployment, maker=second, reviewer=owner) == "approved"
        for who in (owner, second):
            with pytest.raises(ForbiddenError) as refused:
                await _decide(deployment, maker=who, reviewer=who)
            assert refused.value.reason == "self_approval_forbidden"

    asyncio.run(check())
