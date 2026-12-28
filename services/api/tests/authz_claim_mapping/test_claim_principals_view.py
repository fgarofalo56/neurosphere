"""Issue #333: people whose roles come from the Entra role mapping, read from the audit trail."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    ALICE,
    BOB,
    CAROL,
    FINANCE,
    T0,
    policy,
    role,
)
from neurosphere_api.admin.identity import claim_principals
from neurosphere_api.audit.search_store import RepositoryAuditSearchStore
from neurosphere_api.authz import ClaimGrantAuditObserver
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.scope import ClaimGrant, Role

from .test_me_access import CONTROL, MappedHarness, mapped_harness, the_mapping

PATH = "/api/v1/admin/identity/claim-mapped-principals"
NOW = datetime.fromtimestamp(T0, UTC)


def _harness(*policies: Any) -> tuple[MappedHarness, AuditRepository, list[datetime]]:
    admin = policy(ALICE, role(Role.ADMIN, CONTROL), memberships=(FINANCE, CONTROL))
    h = mapped_harness(admin, *policies, mapping=the_mapping())
    recorded_at = [NOW]
    audit = AuditRepository(InMemoryAuditStore(), clock=lambda: recorded_at[0])
    h.client.app.state.audit_search_store = RepositoryAuditSearchStore(audit)  # type: ignore[attr-defined]
    return h, audit, recorded_at


def _apply(h: MappedHarness, audit: AuditRepository, who: str, issued: int, *roles: Role) -> str:
    """What the deriver's observer writes when ``who`` presents a token with a mapped role."""

    async def run() -> str:
        state = h.client.app.state.authz  # type: ignore[attr-defined]
        claims = await state.authenticator.authenticate(h.token(who)["Authorization"])
        scope = (await state.scope_source.derive(claims)).scope
        at = NOW + timedelta(seconds=issued)
        grants = tuple(
            ClaimGrant(
                entry_id=f"entry-{name.value.replace('_', '-')}",
                claim="roles",
                role=name,
                domain_ids=(FINANCE, CONTROL),
                customer_control=True,
                expires_at=at + timedelta(hours=1),
            )
            for name in roles
        )
        observer = ClaimGrantAuditObserver(lambda: audit)
        await observer.on_claim_grants(scope, grants, at, at + timedelta(hours=1))
        return scope.to_contract().principal.principal_id.root

    return asyncio.run(run())


def _get(h: MappedHarness, who: str = ALICE) -> Any:
    return h.client.get(PATH, headers=h.token(who))


def test_each_person_is_listed_once_with_the_latest_roles() -> None:
    h, audit, recorded_at = _harness()
    assert _get(h).json() == {"window_days": 30, "truncated": False, "items": []}
    recorded_at[0] = NOW - timedelta(hours=2)
    bob = _apply(h, audit, BOB, 0, Role.VIEWER)
    carol = _apply(h, audit, CAROL, 0, Role.VIEWER)
    recorded_at[0] = NOW - timedelta(hours=1)
    assert _apply(h, audit, BOB, 60, Role.ADMIN, Role.ANALYST) == bob
    response = _get(h)
    assert response.status_code == 200, response.text
    first, second = response.json()["items"]
    assert (first["principal_id"], second["principal_id"]) == (bob, carol)
    assert first["roles"] == ["admin", "analyst"]
    assert (first["claims"], first["domain_count"]) == (["roles"], 2)
    assert first["last_seen_at"].startswith((NOW - timedelta(hours=1)).strftime("%Y-%m-%dT%H"))
    for raw in (BOB, CAROL, "entry-", "iat="):
        assert raw not in response.text


def test_older_records_and_a_full_page_are_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    h, audit, recorded_at = _harness()
    recorded_at[0] = NOW - timedelta(days=31)
    _apply(h, audit, BOB, 0, Role.VIEWER)
    assert _get(h).json()["items"] == []
    recorded_at[0] = NOW
    _apply(h, audit, BOB, 60, Role.VIEWER)
    carol = _apply(h, audit, CAROL, 60, Role.VIEWER)
    monkeypatch.setattr(claim_principals, "MAX_RECORDS", 1)
    body = _get(h).json()
    assert (body["truncated"], [i["principal_id"] for i in body["items"]]) == (True, [carol])


@pytest.mark.parametrize(
    ("who", "reason"), [(BOB, "customer_scope_required"), (CAROL, "permission_missing")]
)
def test_only_a_deployment_administrator_reads_it(who: str, reason: str) -> None:
    h, _, _ = _harness(
        policy(BOB, role(Role.ADMIN, FINANCE)), policy(CAROL, role(Role.VIEWER, FINANCE))
    )
    response = _get(h, who)
    assert (response.status_code, response.json()["reason"]) == (403, reason)


def test_without_an_audit_search_store_it_is_503() -> None:
    h, _, _ = _harness()
    del h.client.app.state.audit_search_store  # type: ignore[attr-defined]
    response = _get(h)
    assert (response.status_code, response.json()["reason"]) == (503, "audit_search_unconfigured")
