"""Secrecy of the quarantine read routes (PRP-79 item 6): no body field and no field beyond the
record's own in any response; no payload content in denial or error bodies, logs or audit records;
a 403 never reveals whether the component is configured."""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

import pytest
from neurosphere_api.admin.quarantine.models import QuarantineItemView, QuarantineRecordView
from neurosphere_workers.ingestion.models import QuarantineRecord

from .test_admin_producers import CONTOSO_CONTROL_OID, _seed_control_admin, bearer_for
from .test_admin_quarantine import (
    BASE,
    NULL,
    OWN,
    THEIRS,
    VIEWER,
    FakeContainer,
    doc_id_for,
    install,
    make_record,
)
from .world import World

ITEM_FIELDS = set(QuarantineItemView.model_fields)
DETAIL_FIELDS = set(QuarantineRecordView.model_fields)
RECORD_FIELDS = set(QuarantineRecord.model_fields) | {"replayed"}
BODY_KEYS = ("prompt", "response", "completion", "messages", "content", "body")


@pytest.fixture
def qworld(world: World) -> World:
    world.container = install(world)  # type: ignore[attr-defined]
    return world


def audit_text(world: World) -> str:
    docs: list[Any] = []
    for customer in ("contoso", "fabrikam"):
        store = world[customer].audit_store
        for chain in sorted({chain for (chain, _doc) in store._docs}):  # pyright: ignore[reportPrivateUsage]
            docs.extend(store.raw_documents(chain))
    return json.dumps(docs, sort_keys=True, default=str)


def keys_anywhere(value: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            out.add(key)
            out |= keys_anywhere(child)
    elif isinstance(value, list):
        for child in value:
            out |= keys_anywhere(child)
    return out


def test_responses_carry_no_body_field_and_no_field_beyond_the_record(qworld: World) -> None:
    dep = qworld["contoso"]
    headers = bearer_for(dep, CONTOSO_CONTROL_OID)
    listing = dep.client.get(BASE, headers=headers)
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert set(body) == {"items", "next_cursor", "truncated"}
    assert body["items"]
    for item in body["items"]:
        assert set(item) <= ITEM_FIELDS
        assert set(item) <= RECORD_FIELDS
    for n in (OWN, NULL):
        detail = dep.client.get(f"{BASE}/{doc_id_for(n)}", headers=headers)
        assert detail.status_code == 200, detail.text
        payload = detail.json()
        assert set(payload) <= DETAIL_FIELDS
        assert set(payload) <= RECORD_FIELDS
        # Only the payload member may hold nested keys, and none of them is a body field.
        nested = keys_anywhere(payload.get("payload"))
        assert not nested & set(BODY_KEYS)
    assert keys_anywhere(body) & set(BODY_KEYS) == set()


def test_a_record_with_a_body_field_is_never_served(
    qworld: World, caplog: pytest.LogCaptureFixture
) -> None:
    """A tampered blob (body field in the payload, or an extra top-level member) is unreadable:
    it is answered like a missing record and its content appears nowhere."""
    sentinel = f"body-{uuid.uuid4().hex}"
    container = qworld.container  # type: ignore[attr-defined]
    base = make_record(7, customer_id="contoso").model_dump(mode="json")
    in_payload = {**base, "doc_id": doc_id_for(7), "payload": {"prompt": sentinel}}
    extra_member = {**base, "doc_id": doc_id_for(8), "body": sentinel}
    container.put_raw(f"records/{doc_id_for(7)}.json", json.dumps(in_payload).encode())
    container.put_raw(f"records/{doc_id_for(8)}.json", json.dumps(extra_member).encode())
    dep = qworld["contoso"]
    headers = bearer_for(dep, CONTOSO_CONTROL_OID)
    with caplog.at_level(logging.DEBUG):
        responses = [
            dep.client.get(f"{BASE}/{doc_id_for(7)}", headers=headers),
            dep.client.get(f"{BASE}/{doc_id_for(8)}", headers=headers),
            dep.client.get(BASE, headers=headers),
        ]
    assert [r.status_code for r in responses] == [404, 404, 200]
    listed = {i["doc_id"] for i in responses[2].json()["items"]}
    assert not listed & {doc_id_for(7), doc_id_for(8)}
    for text in [r.text for r in responses] + [caplog.text, audit_text(qworld)]:
        assert sentinel not in text


def test_payload_content_is_absent_from_denials_errors_logs_and_audit(
    qworld: World, caplog: pytest.LogCaptureFixture
) -> None:
    sentinel = f"payload-{uuid.uuid4().hex}"
    container: FakeContainer = qworld.container  # type: ignore[attr-defined]
    container.put(make_record(OWN, customer_id="contoso", payload={"marker": sentinel}))
    container.put(make_record(THEIRS, customer_id="fabrikam", payload={"marker": sentinel}))
    dep = qworld["contoso"]
    admin = bearer_for(dep, CONTOSO_CONTROL_OID)
    with caplog.at_level(logging.DEBUG):
        refused = [
            dep.client.get(BASE, headers=dep.bearer(VIEWER)),
            dep.client.get(f"{BASE}/{doc_id_for(OWN)}", headers=dep.bearer(VIEWER)),
            dep.client.get(BASE),
            dep.client.get(f"{BASE}/{doc_id_for(OWN)}"),
        ]
        errors = [
            dep.client.get(f"{BASE}/{doc_id_for(THEIRS)}", headers=admin),
            dep.client.get(f"{BASE}/{doc_id_for(99)}", headers=admin),
            dep.client.get(f"{BASE}/{'A' * 64}", headers=admin),
            dep.client.get(BASE, headers=admin, params={"cursor": "../x"}),
        ]
        read = dep.client.get(f"{BASE}/{doc_id_for(OWN)}", headers=admin)
    assert [r.status_code for r in refused] == [403, 403, 401, 401]
    assert [r.status_code for r in errors] == [404, 404, 422, 422]
    assert read.status_code == 200 and sentinel in read.text  # the one place it belongs
    outputs = {
        "denial bodies": " ".join(r.text for r in refused),
        "error bodies": " ".join(r.text for r in errors),
        "log": caplog.text,
        "audit": audit_text(qworld),
    }
    for label, text in outputs.items():
        assert sentinel not in text, f"{label} leaked payload content"
    # Another customer's detail never carries its customer id in the answer either.
    assert "fabrikam" not in " ".join(r.text for r in errors)


def test_403_does_not_reveal_whether_the_component_is_configured(world: World) -> None:
    """Same refused caller, reader present vs absent: the same status and problem body."""
    dep = world["contoso"]
    path = f"{BASE}/{doc_id_for(OWN)}"
    absent = dep.client.get(path, headers=dep.bearer(VIEWER))
    # Install a reader only now (``install`` also seeds records and the control admins).
    install(world)
    present = dep.client.get(path, headers=dep.bearer(VIEWER))
    assert absent.status_code == present.status_code == 403
    for key in ("title", "detail", "reason", "status", "type"):
        assert absent.json().get(key) == present.json().get(key), key
    assert "quarantine" not in absent.text.lower().replace("/admin/quarantine", "")
    assert "unconfigured" not in absent.text and "unconfigured" not in present.text


def test_unconfigured_503_names_only_the_reason_code(world: World) -> None:
    dep = world["contoso"]
    _seed_control_admin(dep, CONTOSO_CONTROL_OID, expires_in=3600)
    response = dep.client.get(BASE, headers=bearer_for(dep, CONTOSO_CONTROL_OID))
    assert response.status_code == 503, response.text
    assert response.json()["reason"] == "quarantine_unconfigured"
    for needle in ("connection", "account", "AccountKey", "blob.core"):
        assert needle not in response.text
