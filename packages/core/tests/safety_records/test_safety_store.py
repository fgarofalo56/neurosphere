"""PRP-131 item 1: the store is create-only, idempotent by id, conflict on a different body."""

from __future__ import annotations

import pytest
from neurosphere_core.errors import StaleVersionError
from neurosphere_core.evaluation.safety import (
    CONFLICT,
    InMemorySafetyEvaluationStore,
    idempotent_record_id,
    request_digest,
    validate_record,
)

from .safety_world import CUSTOMER, DOMAIN_A, DOMAIN_B, VERSION_A, fresh_key, principal_id, request


def _record(key: str, **patch: object) -> object:
    body = {
        "schema_version": "1.0.0",
        "record_id": idempotent_record_id(CUSTOMER, DOMAIN_A, VERSION_A, principal_id("b"), key),
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "domain_id": DOMAIN_A,
        "subject_id": VERSION_A,
        "method": "benchmark",
        "origin": "imported",
        "tool_ref": None,
        "attack_categories": [],
        "performed_at": "2026-11-30T10:00:00Z",
        "performed_by": None,
        "findings_by_severity": {
            "critical": 0,
            "high": None,
            "medium": None,
            "low": None,
            "info": None,
        },
        "passed": None,
        "evidence_refs": [],
        "imported_artifact_sha256": None,
        "dataset": None,
        "recorded_by": principal_id("b"),
        "recorded_at": "2026-12-01T12:00:00Z",
    }
    body.update(patch)
    return validate_record(body)


async def test_put_is_idempotent_and_unknown_counts_stay_null() -> None:
    store = InMemorySafetyEvaluationStore()
    record = _record(fresh_key())
    first = await store.put(record, request_digest="d1")  # type: ignore[arg-type]
    again = await store.put(record, request_digest="d1")  # type: ignore[arg-type]
    assert first.created and not again.created
    counts = again.stored.record.findings_by_severity
    assert counts.critical is not None and counts.critical.root == 0
    assert counts.high is None and counts.info is None
    assert again.stored.record.passed is None


async def test_the_same_id_with_another_digest_is_a_conflict() -> None:
    store = InMemorySafetyEvaluationStore()
    record = _record(fresh_key())
    await store.put(record, request_digest="d1")  # type: ignore[arg-type]
    with pytest.raises(StaleVersionError) as raised:
        await store.put(record, request_digest="d2")  # type: ignore[arg-type]
    assert raised.value.reason == CONFLICT


async def test_reads_are_partition_bound() -> None:
    store = InMemorySafetyEvaluationStore()
    record = _record(fresh_key())
    await store.put(record, request_digest="d1")  # type: ignore[arg-type]
    rid = record.record_id.root  # type: ignore[attr-defined]
    assert await store.get(CUSTOMER, DOMAIN_A, rid) is not None
    assert await store.get(CUSTOMER, DOMAIN_B, rid) is None
    assert await store.get("other", DOMAIN_A, rid) is None
    assert await store.list_for_subject(CUSTOMER, DOMAIN_B, VERSION_A) == []


async def test_list_is_newest_performed_first() -> None:
    store = InMemorySafetyEvaluationStore()
    for day in ("2026-11-01", "2026-11-20", "2026-11-10"):
        await store.put(
            _record(fresh_key(), performed_at=f"{day}T00:00:00Z"),  # type: ignore[arg-type]
            request_digest=day,
        )
    rows = await store.list_for_subject(CUSTOMER, DOMAIN_A, VERSION_A)
    assert [r.record.performed_at.root[:10] for r in rows] == [
        "2026-11-20",
        "2026-11-10",
        "2026-11-01",
    ]


def test_ids_cover_principal_and_key() -> None:
    key = fresh_key()
    a = idempotent_record_id(CUSTOMER, DOMAIN_A, VERSION_A, principal_id("b"), key)
    assert a == idempotent_record_id(CUSTOMER, DOMAIN_A, VERSION_A, principal_id("b"), key)
    assert a != idempotent_record_id(CUSTOMER, DOMAIN_A, VERSION_A, principal_id("c"), key)
    assert a != idempotent_record_id(CUSTOMER, DOMAIN_B, VERSION_A, principal_id("b"), key)
    assert a != idempotent_record_id(CUSTOMER, DOMAIN_A, VERSION_A, principal_id("b"), fresh_key())


def test_the_digest_ignores_the_key_and_sees_every_other_field() -> None:
    a, b = request(), request()
    assert request_digest(a) == request_digest(b)
    assert request_digest(a) != request_digest(request(passed=True))
    assert request_digest(a) != request_digest(request(findings={"critical": 1}))
