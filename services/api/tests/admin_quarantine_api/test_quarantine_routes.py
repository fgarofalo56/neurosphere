"""PRP-79 item 3: quarantine read routes, visibility, validation and authorization."""

from __future__ import annotations

import json

import pytest
from neurosphere_workers.ingestion.reasons import QuarantineReason
from quarantine_world import (  # pyright: ignore[reportMissingImports]
    ANALYST,
    BASE,
    DOMAIN_ADMIN,
    OTHER_CUSTOMER,
    FakeContainer,
    QuarantineWorld,
    configure_env,
    doc_id_for,
    make_record,
)

ITEM_KEYS = {
    "doc_id",
    "reason",
    "attempts",
    "quarantined_at",
    "source_id",
    "event_id",
    "replayed",
}


@pytest.fixture(autouse=True)
def _auth(monkeypatch: pytest.MonkeyPatch) -> None:
    configure_env(monkeypatch)


def _world() -> QuarantineWorld:
    container = FakeContainer()
    container.put(make_record(1, reason=QuarantineReason.INVALID_SCHEMA, day=1))
    container.put(make_record(2, reason=QuarantineReason.INVALID_WIRE, day=1, sha=True))
    container.put(make_record(3, reason=QuarantineReason.INVALID_SCHEMA, day=2))
    container.mark_replayed(doc_id_for(3))
    return QuarantineWorld.build(container)


def test_list_page_shape_and_replayed_flag() -> None:
    world = _world()
    response = world.client().get(BASE, headers=world.auth())
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"items", "next_cursor", "truncated"}
    assert body["next_cursor"] is None and body["truncated"] is False
    assert {i["doc_id"] for i in body["items"]} == {doc_id_for(n) for n in (1, 2, 3)}
    assert all(set(i) == ITEM_KEYS for i in body["items"])
    replayed = {i["doc_id"]: i["replayed"] for i in body["items"]}
    assert replayed == {doc_id_for(1): False, doc_id_for(2): False, doc_id_for(3): True}


def test_filter_by_reason_and_date() -> None:
    world = _world()
    c, h = world.client(), world.auth()
    by_reason = c.get(BASE, params={"reason": "invalid_wire"}, headers=h).json()
    assert [i["doc_id"] for i in by_reason["items"]] == [doc_id_for(2)]
    by_date = c.get(BASE, params={"date": "2026-12-02"}, headers=h).json()
    assert [i["doc_id"] for i in by_date["items"]] == [doc_id_for(3)]
    both = c.get(BASE, params={"date": "2026-12-01", "reason": "invalid_schema"}, headers=h).json()
    assert [i["doc_id"] for i in both["items"]] == [doc_id_for(1)]


@pytest.mark.parametrize(
    "params",
    [{"reason": "nope"}, {"date": "12/01/2026"}, {"limit": 0}, {"limit": 201}, {"cursor": "../x"}],
)
def test_bad_query_is_422_before_storage(params: dict[str, object]) -> None:
    world = _world()
    response = world.client().get(BASE, params=params, headers=world.auth())
    assert response.status_code == 422
    assert world.container.calls == []


def test_detail_returns_record_with_payload() -> None:
    world = _world()
    response = world.client().get(f"{BASE}/{doc_id_for(1)}", headers=world.auth())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["payload"] == {"event_id": "ev-1"}
    assert body["payload_sha256"] is None and body["customer_id"] == "contoso"
    assert body["replayed"] is False and body["reason"] == "invalid_schema"


def test_detail_returns_hash_and_size_when_unparsed() -> None:
    world = _world()
    body = world.client().get(f"{BASE}/{doc_id_for(2)}", headers=world.auth()).json()
    assert body["payload"] is None
    assert body["payload_sha256"] == "a" * 64 and body["payload_bytes"] == 10


def test_detail_replayed_flag_and_missing() -> None:
    world = _world()
    c, h = world.client(), world.auth()
    assert c.get(f"{BASE}/{doc_id_for(3)}", headers=h).json()["replayed"] is True
    missing = c.get(f"{BASE}/{doc_id_for(99)}", headers=h)
    assert missing.status_code == 404


@pytest.mark.parametrize(
    "doc_id",
    [
        "..%2F..%2Fsecrets",
        "records%2F" + "a" * 64,
        "a" * 63,
        "A" * 64,
        "a" * 64 + ".json",
        "%2e%2e",
        "a" * 65,
        "g" * 64,
    ],
)
def test_invalid_doc_id_is_422_and_never_reaches_storage(doc_id: str) -> None:
    world = QuarantineWorld.build(FakeContainer())
    response = world.client().get(f"{BASE}/{doc_id}", headers=world.auth())
    assert response.status_code in (404, 422)
    assert world.container.calls == []
    if "%2F" not in doc_id:
        assert response.status_code == 422


def test_other_customers_record_is_404_and_null_customer_is_visible() -> None:
    container = FakeContainer()
    container.put(make_record(1, customer_id=OTHER_CUSTOMER))
    container.put(make_record(2, customer_id=None))
    # Metadata lies: it says contoso, the record says fabrikam. The record wins.
    container.put(
        make_record(3, customer_id=OTHER_CUSTOMER),
        meta={"reason": "invalid_schema", "customer_id": "contoso"},
    )
    world = QuarantineWorld.build(container)
    c, h = world.client(), world.auth()
    assert c.get(f"{BASE}/{doc_id_for(1)}", headers=h).status_code == 404
    assert c.get(f"{BASE}/{doc_id_for(3)}", headers=h).status_code == 404
    assert c.get(f"{BASE}/{doc_id_for(2)}", headers=h).status_code == 200
    listed = c.get(BASE, headers=h).json()
    assert [i["doc_id"] for i in listed["items"]] == [doc_id_for(2)]


def test_no_body_field_is_ever_returned() -> None:
    container = FakeContainer()
    container.put(make_record(1, payload={"event_id": "ev-1", "meta": {"k": 1}}))
    # A blob written outside the sink with a body field is unreadable, not returned.
    bad = make_record(2).model_dump(mode="json")
    bad["payload"] = {"prompt": "secret words"}
    container.put_raw(f"records/{doc_id_for(2)}.json", json.dumps(bad).encode(), {})
    world = QuarantineWorld.build(container)
    c, h = world.client(), world.auth()
    listed = c.get(BASE, headers=h)
    detail = c.get(f"{BASE}/{doc_id_for(1)}", headers=h)
    refused = c.get(f"{BASE}/{doc_id_for(2)}", headers=h)
    assert refused.status_code == 404
    for response in (listed, detail, refused):
        assert "secret words" not in response.text and "prompt" not in response.text
    assert [i["doc_id"] for i in listed.json()["items"]] == [doc_id_for(1)]


@pytest.mark.parametrize("who", [DOMAIN_ADMIN, ANALYST])
def test_non_customer_level_callers_get_403_with_denial_record(who: str) -> None:
    world = _world()
    c, h = world.client(), world.auth(who)
    calls = [c.get(BASE, headers=h), c.get(f"{BASE}/{doc_id_for(1)}", headers=h)]
    assert [r.status_code for r in calls] == [403, 403]
    assert world.container.calls == []
    assert (
        "customer_scope_required" in world.audit_text()
        or "permission_missing" in world.audit_text()
    )


def test_unauthenticated_is_401() -> None:
    world = _world()
    assert world.client().get(BASE).status_code == 401
    assert world.container.calls == []


def test_unconfigured_is_503_with_reason_code() -> None:
    world = QuarantineWorld.build(configured=False)
    assert world.composed.registry.get("quarantine_reader").state == "disabled"
    c, h = world.client(), world.auth()
    for path in (BASE, f"{BASE}/{doc_id_for(1)}"):
        response = c.get(path, headers=h)
        assert response.status_code == 503
        assert "quarantine_unconfigured" in response.text


def test_unconfigured_does_not_leak_to_unauthorized_callers() -> None:
    world = QuarantineWorld.build(configured=False)
    response = world.client().get(BASE, headers=world.auth(ANALYST))
    assert response.status_code == 403
