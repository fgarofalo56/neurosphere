"""ABAC negative suite for the quarantine read routes (PRP-79 item 6).

The suite world (``world.py``) serves the real router table, so ``/api/v1/admin/quarantine`` is
mounted; this module installs a ``QuarantineReader`` over one shared fake blob container on each
deployment's ``app.state`` (additive: the shared harness files are not edited) and asserts that
BOTH routes (list and detail) refuse, per dimension, with a recorded denial and no storage touch:

=====================================  ====================================================
Dimension                              Expected result
=====================================  ====================================================
anonymous                              401, no storage call
viewer / analyst / steward / auditor   403 ``permission_missing`` (no ``config.manage``)
``config.manage`` in an ordinary       403 ``customer_scope_required`` (no bypass)
domain (domain admin)
security auditor on the control        403 (privileged roles have no bypass)
domain
expired customer-control admin         403 ``permission_missing``
customer-control admin                 200, own customer's and null-customer records only
another customer's record              404 ``quarantine_record_not_found`` / absent from lists
blob metadata disagrees with record    the RECORD decides: never leaks to the metadata's customer
invalid ``doc_id`` / ``cursor``        422 (or 404 when the shape cannot route), zero storage calls
=====================================  ====================================================
"""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_api.admin.quarantine.reader import QuarantineReader
from neurosphere_core.auth.scope import (
    PolicyRoleAssignment,
    PrincipalPolicy,
    Role,
    customer_control_domain_id,
    principal_document_id,
)
from neurosphere_workers.ingestion.models import QuarantineRecord
from neurosphere_workers.ingestion.reasons import QuarantineReason
from neurosphere_workers.quarantine.blob import record_blob_name, record_metadata

from .test_admin_producers import (  # pyright: ignore[reportPrivateUsage]
    CONTOSO_CONTROL_OID,
    EXPIRED_ADMIN_OID,
    FABRIKAM_CONTROL_OID,
    _seed_control_admin,
    bearer_for,
    pid_of,
)
from .world import Deployment, Who, World, at, domain_id

BASE = "/api/v1/admin/quarantine"
FIN = "finance"
VIEWER = Who("contoso", FIN, Role.VIEWER)
ANALYST = Who("contoso", FIN, Role.ANALYST)
STEWARD = Who("contoso", FIN, Role.DOMAIN_STEWARD)
AUDITOR = Who("contoso", FIN, Role.SECURITY_AUDITOR)
DOMAIN_ADMIN = Who("contoso", FIN, Role.ADMIN)
OPS_ADMIN = Who("contoso", "operations", Role.ADMIN)
AUDITOR_CONTROL_OID = "a1b2c3d4-0000-4000-8000-00000000c079"
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def doc_id_for(n: int) -> str:
    return hashlib.sha256(f"authz-quarantine-{n}".encode()).hexdigest()


def make_record(
    n: int, *, customer_id: str | None, payload: dict[str, Any] | None = None
) -> QuarantineRecord:
    when = T0 + timedelta(minutes=n)
    return QuarantineRecord(
        doc_id=doc_id_for(n),
        reason=QuarantineReason.INVALID_SCHEMA,
        attempts=2,
        partition_id="0",
        offset=str(n),
        sequence_number=n,
        enqueued_time=when,
        quarantined_at=when,
        customer_id=customer_id,
        source_id="src-app",
        event_id=f"ev-{n}",
        payload=payload if payload is not None else {"event_id": f"ev-{n}"},
    )


@dataclass
class _Item:
    name: str
    metadata: Mapping[str, str] | None


class _Download:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def readall(self) -> bytes:
        return self._data


@dataclass
class FakeContainer:
    """In-memory ``BlobContainer`` shared by both deployments; ``calls`` logs every touch."""

    blobs: dict[str, tuple[bytes, dict[str, str]]] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def put(self, record: QuarantineRecord, *, meta: dict[str, str] | None = None) -> None:
        self.blobs[record_blob_name(record.doc_id)] = (
            record.model_dump_json().encode(),
            record_metadata(record) if meta is None else meta,
        )

    def put_raw(self, name: str, data: bytes, meta: dict[str, str] | None = None) -> None:
        self.blobs[name] = (data, meta or {})

    async def upload_blob(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append("upload")
        raise AssertionError("the read API never writes")

    async def download_blob(self, blob: str) -> _Download:
        from azure.core.exceptions import ResourceNotFoundError

        self.calls.append(f"download:{blob}")
        if blob not in self.blobs:
            raise ResourceNotFoundError("missing")
        return _Download(self.blobs[blob][0])

    def list_blobs(
        self, name_starts_with: str | None = None, include: list[str] | None = None
    ) -> AsyncIterator[_Item]:
        self.calls.append(f"list:{name_starts_with}")
        names = sorted(n for n in self.blobs if n.startswith(name_starts_with or ""))

        async def gen() -> AsyncIterator[_Item]:
            for name in names:
                yield _Item(name, self.blobs[name][1])

        return gen()


# n -> (record customer, blob metadata customer override: "same" | "none" | <customer>)
OWN, THEIRS, NULL, MISMATCH_CLAIMS_OURS, NO_META_THEIRS, MISMATCH_CLAIMS_THEIRS = 1, 2, 3, 4, 5, 6


def seed_records(container: FakeContainer) -> None:
    container.put(make_record(OWN, customer_id="contoso"))
    container.put(make_record(THEIRS, customer_id="fabrikam"))
    container.put(make_record(NULL, customer_id=None))
    # Metadata says contoso, the stored record says fabrikam: the record is the authority.
    mismatch = make_record(MISMATCH_CLAIMS_OURS, customer_id="fabrikam")
    container.put(mismatch, meta={**record_metadata(mismatch), "customer_id": "contoso"})
    # No customer in the metadata at all, the record is fabrikam's.
    stripped = make_record(NO_META_THEIRS, customer_id="fabrikam")
    meta = record_metadata(stripped)
    meta.pop("customer_id", None)
    container.put(stripped, meta=meta)
    # Metadata says fabrikam, the record says contoso: fails closed for contoso (pre-filter).
    flipped = make_record(MISMATCH_CLAIMS_THEIRS, customer_id="contoso")
    container.put(flipped, meta={**record_metadata(flipped), "customer_id": "fabrikam"})


def install(world: World) -> FakeContainer:
    container = FakeContainer()
    seed_records(container)
    for dep in world.deployments.values():
        dep.app.state.quarantine_reader = QuarantineReader(container)
    _seed_control_admin(world["contoso"], CONTOSO_CONTROL_OID, expires_in=7 * 24 * 3600)
    _seed_control_admin(world["contoso"], EXPIRED_ADMIN_OID, expires_in=10)
    _seed_control_admin(world["fabrikam"], FABRIKAM_CONTROL_OID, expires_in=7 * 24 * 3600)
    _seed_auditor_on_control(world["contoso"])
    container.calls.clear()
    return container


def _seed_auditor_on_control(dep: Deployment) -> None:
    fin = domain_id(dep.customer, FIN)
    control = customer_control_domain_id("commercial", dep.customer)
    principal = pid_of(AUDITOR_CONTROL_OID, dep.customer)
    dep.repo.put_principal(
        PrincipalPolicy(
            id=principal_document_id(principal),
            customer_id=dep.customer,
            principal_id=principal,
            domain_memberships=(fin, control),
            role_assignments=(
                PolicyRoleAssignment(
                    assignment_id="ra-auditor",
                    role=Role.SECURITY_AUDITOR,
                    domain_ids=(fin, control),
                    expires_at=at(7 * 24 * 3600),
                ),
            ),
        )
    )


@dataclass(frozen=True)
class Route:
    name: str
    path: str


ROUTES: tuple[Route, ...] = (
    Route("list", BASE),
    Route("detail", f"{BASE}/{doc_id_for(OWN)}"),
)


@pytest.fixture
def qworld(world: World) -> World:
    world.container = install(world)  # type: ignore[attr-defined]
    return world


def container_of(world: World) -> FakeContainer:
    return world.container  # type: ignore[attr-defined,no-any-return]


def reasons(dep: Deployment) -> list[str]:
    return [a.reason for a in dep.recorder.attempts]


def ids_of(response: Any) -> list[str]:
    return sorted(i["doc_id"] for i in response.json()["items"])


def test_every_route_in_the_inventory_has_a_case() -> None:
    from fastapi.routing import APIRoute
    from neurosphere_api.admin.quarantine import router as quarantine_router

    served = {
        (BASE + (r.path if r.path != "/" else ""), m)
        for r in quarantine_router.build_router().routes
        if isinstance(r, APIRoute)
        for m in sorted(r.methods or ())
    }
    cases = {(r.path.replace(doc_id_for(OWN), "{doc_id}"), "GET") for r in ROUTES}
    assert served == cases


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_anonymous_is_401_without_storage_calls(qworld: World, route: Route) -> None:
    dep = qworld["contoso"]
    response = dep.client.get(route.path)
    assert response.status_code == 401, response.text
    bad = dep.client.get(route.path, headers={"Authorization": "Bearer not-a-token"})
    assert bad.status_code == 401, bad.text
    assert container_of(qworld).calls == []


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
@pytest.mark.parametrize("who", [VIEWER, ANALYST, STEWARD, AUDITOR], ids=lambda w: w.role.value)
def test_roles_without_config_manage(qworld: World, route: Route, who: Who) -> None:
    dep = qworld["contoso"]
    before = len(dep.recorder.attempts)
    response = dep.client.get(route.path, headers=dep.bearer(who))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "permission_missing"
    assert "permission_missing" in reasons(dep)
    assert len(dep.recorder.attempts) == before + 1
    assert container_of(qworld).calls == []


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
@pytest.mark.parametrize("who", [DOMAIN_ADMIN, OPS_ADMIN], ids=lambda w: w.domain)
def test_domain_scoped_config_manage_is_not_enough(qworld: World, route: Route, who: Who) -> None:
    dep = qworld["contoso"]
    before = len(dep.recorder.attempts)
    response = dep.client.get(route.path, headers=dep.bearer(who))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "customer_scope_required"
    assert "customer_scope_required" in reasons(dep)
    assert len(dep.recorder.attempts) == before + 1
    assert container_of(qworld).calls == []


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_privileged_role_on_the_control_domain_has_no_bypass(qworld: World, route: Route) -> None:
    dep = qworld["contoso"]
    response = dep.client.get(route.path, headers=bearer_for(dep, AUDITOR_CONTROL_OID))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "permission_missing"
    assert container_of(qworld).calls == []


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_expired_customer_control_admin(qworld: World, route: Route) -> None:
    dep = qworld["contoso"]
    qworld.clock.advance(11)  # the seeded assignment lapsed
    response = dep.client.get(route.path, headers=bearer_for(dep, EXPIRED_ADMIN_OID))
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "permission_missing"
    assert "permission_missing" in reasons(dep)
    assert container_of(qworld).calls == []


@pytest.mark.parametrize("route", ROUTES, ids=lambda r: r.name)
def test_denial_precedes_unconfigured_503(world: World, route: Route) -> None:
    """No reader on ``app.state``: a refused caller still gets 403, never the 503 state."""
    dep = world["contoso"]
    _seed_control_admin(dep, CONTOSO_CONTROL_OID, expires_in=7 * 24 * 3600)
    denied = dep.client.get(route.path, headers=dep.bearer(VIEWER))
    assert denied.status_code == 403, denied.text
    admin = dep.client.get(route.path, headers=bearer_for(dep, CONTOSO_CONTROL_OID))
    assert admin.status_code == 503, admin.text
    assert admin.json()["reason"] == "quarantine_unconfigured"


def test_customer_admin_lists_own_and_null_customer_records_only(qworld: World) -> None:
    dep = qworld["contoso"]
    response = dep.client.get(BASE, headers=bearer_for(dep, CONTOSO_CONTROL_OID))
    assert response.status_code == 200, response.text
    # OWN and NULL only. The flipped-metadata record fails closed; every fabrikam record is out.
    assert ids_of(response) == sorted([doc_id_for(OWN), doc_id_for(NULL)])


def test_other_customer_admin_lists_its_own_only(qworld: World) -> None:
    fab = qworld["fabrikam"]
    response = fab.client.get(BASE, headers=bearer_for(fab, FABRIKAM_CONTROL_OID))
    assert response.status_code == 200, response.text
    # THEIRS, both mismatch cases of fabrikam's (the stored record says fabrikam) and NULL.
    # The metadata-says-contoso record IS fabrikam's, but the pre-filter hides it (fail closed).
    expected = sorted(doc_id_for(n) for n in (THEIRS, NULL, NO_META_THEIRS))
    assert ids_of(response) == expected
    assert doc_id_for(OWN) not in response.text


@pytest.mark.parametrize("n", [THEIRS, MISMATCH_CLAIMS_OURS, NO_META_THEIRS])
def test_other_customers_record_is_404_on_detail(qworld: World, n: int) -> None:
    dep = qworld["contoso"]
    headers = bearer_for(dep, CONTOSO_CONTROL_OID)
    response = dep.client.get(f"{BASE}/{doc_id_for(n)}", headers=headers)
    assert response.status_code == 404, response.text
    assert response.json()["reason"] == "quarantine_record_not_found"
    missing = dep.client.get(f"{BASE}/{doc_id_for(99)}", headers=headers)
    # Another customer's record answers exactly like a missing one.
    assert missing.status_code == 404
    assert missing.json()["reason"] == response.json()["reason"]
    assert missing.json()["title"] == response.json()["title"]
    assert missing.json()["detail"] == response.json()["detail"]
    assert "fabrikam" not in response.text


def test_metadata_mismatch_never_leaks_to_the_claimed_customer(qworld: World) -> None:
    dep = qworld["contoso"]
    headers = bearer_for(dep, CONTOSO_CONTROL_OID)
    listing = dep.client.get(BASE, headers=headers)
    assert doc_id_for(MISMATCH_CLAIMS_OURS) not in listing.text
    detail = dep.client.get(f"{BASE}/{doc_id_for(MISMATCH_CLAIMS_OURS)}", headers=headers)
    assert detail.status_code == 404
    assert "fabrikam" not in detail.text and "fabrikam" not in listing.text


def test_null_customer_record_is_visible_to_each_customer_admin(qworld: World) -> None:
    for customer, oid in (("contoso", CONTOSO_CONTROL_OID), ("fabrikam", FABRIKAM_CONTROL_OID)):
        dep = qworld[customer]
        response = dep.client.get(f"{BASE}/{doc_id_for(NULL)}", headers=bearer_for(dep, oid))
        assert response.status_code == 200, response.text
        assert response.json()["customer_id"] is None


def test_customer_admin_reads_own_detail(qworld: World) -> None:
    dep = qworld["contoso"]
    response = dep.client.get(
        f"{BASE}/{doc_id_for(OWN)}", headers=bearer_for(dep, CONTOSO_CONTROL_OID)
    )
    assert response.status_code == 200, response.text
    assert response.json()["customer_id"] == "contoso"


def test_filters_never_widen_the_customer(qworld: World) -> None:
    dep = qworld["contoso"]
    headers = {**bearer_for(dep, CONTOSO_CONTROL_OID), "X-Customer-Id": "fabrikam"}
    for params in (
        {"reason": "invalid_schema"},
        {"date": "2026-12-01"},
        {"limit": "200", "customer_id": "fabrikam"},
    ):
        response = dep.client.get(BASE, headers=headers, params=params)
        assert response.status_code == 200, response.text
        assert set(ids_of(response)) <= {doc_id_for(OWN), doc_id_for(NULL)}


@pytest.mark.parametrize(
    "doc_id",
    [
        "..%2Fx",
        "..%2F..%2Fsecrets",
        "records%2F" + "a" * 64,
        "%2e%2e",
        "..",
        "A" * 64,
        "a" * 63,
        "a" * 65,
        "g" * 64,
        "a" * 64 + ".json",
        "a" * 63 + "%2F",
        "a" * 32 + "%00" + "a" * 29,
    ],
)
def test_invalid_doc_id_never_reaches_storage(qworld: World, doc_id: str) -> None:
    dep = qworld["contoso"]
    response = dep.client.get(f"{BASE}/{doc_id}", headers=bearer_for(dep, CONTOSO_CONTROL_OID))
    assert response.status_code in (404, 422), response.text
    assert container_of(qworld).calls == []
    if "%2F" not in doc_id and doc_id != "..":
        assert response.status_code == 422


@pytest.mark.parametrize("doc_id", ["a" * 63, "A" * 64, "x/" + "a" * 62, "%2e%2e"])
def test_invalid_doc_id_from_a_refused_caller_is_still_403(qworld: World, doc_id: str) -> None:
    dep = qworld["contoso"]
    response = dep.client.get(f"{BASE}/{doc_id}", headers=dep.bearer(VIEWER))
    assert response.status_code in (403, 404), response.text
    assert container_of(qworld).calls == []
    if "/" not in doc_id:
        assert response.status_code == 403


@pytest.mark.parametrize(
    "cursor",
    [
        "../x",
        "..%2Fx",
        "%2e%2e",
        "A" * 64,
        "a" * 63,
        "a" * 65,
        "a" * 64 + "/",
        "records/" + "a" * 64,
        "a/" + "a" * 62,
        "a" * 63 + "\n",
    ],
)
def test_invalid_cursor_is_422_without_storage_calls(qworld: World, cursor: str) -> None:
    dep = qworld["contoso"]
    response = dep.client.get(
        BASE, headers=bearer_for(dep, CONTOSO_CONTROL_OID), params={"cursor": cursor}
    )
    assert response.status_code == 422, response.text
    assert container_of(qworld).calls == []


@pytest.mark.parametrize("params", [{"date": "2026-12-1"}, {"limit": "0"}, {"limit": "201"}])
def test_other_bad_query_values_are_422_without_storage_calls(
    qworld: World, params: dict[str, str]
) -> None:
    dep = qworld["contoso"]
    response = dep.client.get(BASE, headers=bearer_for(dep, CONTOSO_CONTROL_OID), params=params)
    assert response.status_code == 422, response.text
    assert container_of(qworld).calls == []


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_no_write_method_exists(qworld: World, method: str) -> None:
    dep = qworld["contoso"]
    headers = bearer_for(dep, CONTOSO_CONTROL_OID)
    before = dict(container_of(qworld).blobs)
    for path in (BASE, f"{BASE}/{doc_id_for(OWN)}", f"{BASE}/{doc_id_for(OWN)}/replay"):
        response = dep.client.request(method, path, headers=headers, json={})
        assert response.status_code in (404, 405), f"{method} {path}: {response.status_code}"
    assert container_of(qworld).blobs == before
    assert "upload" not in container_of(qworld).calls
