from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest
from neurosphere_api.ingest import IngestSettings
from neurosphere_api.ingest.reasons import ReasonCode
from pydantic import ValidationError

from .conftest import AsyncHarness

Factory = Callable[..., AsyncHarness]


async def _until(predicate: Callable[[], bool]) -> None:
    for _ in range(500):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


async def test_unset_limit_accepts_every_concurrent_request(
    make_async_harness: Factory,
) -> None:
    h = make_async_harness()
    tasks = [asyncio.create_task(h.post_trace(f"b7ad6b71692033{i:02d}")) for i in range(5)]
    await _until(lambda: h.publisher.entered == 5)
    h.publisher.release.set()
    responses = await asyncio.gather(*tasks)
    assert [r.status_code for r in responses] == [202] * 5
    assert h.service.overloaded == 0
    assert len(h.publisher.messages) == 5


async def test_excess_requests_get_429_at_once_and_publish_nothing(
    make_async_harness: Factory,
) -> None:
    h = make_async_harness(ingest=IngestSettings(max_in_flight=2))
    held = [asyncio.create_task(h.post_trace(f"b7ad6b71692033{i:02d}")) for i in range(2)]
    await _until(lambda: h.publisher.entered == 2)
    assert h.service.in_flight == 2

    refused = await h.post_trace("deadbeefdeadbeef")  # answered while the others are held
    assert refused.status_code == 429
    assert refused.headers["retry-after"] == "1"
    assert refused.json()["reason"] == ReasonCode.INGEST_OVERLOADED
    assert "deadbeefdeadbeef" not in refused.text  # no payload echo
    assert h.service.overloaded == 1
    assert h.publisher.entered == 2  # nothing was published for the refused request
    assert h.publisher.messages == []

    h.publisher.release.set()
    accepted = await asyncio.gather(*held)
    assert [r.status_code for r in accepted] == [202, 202]
    assert len(h.publisher.messages) == 2
    assert h.service.in_flight == 0


async def test_slot_is_released_after_completion_and_after_failure(
    make_async_harness: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    h = make_async_harness(ingest=IngestSettings(max_in_flight=1))
    h.publisher.release.set()
    assert (await h.post_trace()).status_code == 202
    assert h.service.in_flight == 0

    async def boom(_messages: object) -> None:
        raise RuntimeError("synthetic publish failure")

    monkeypatch.setattr(h.publisher, "publish", boom)
    with pytest.raises(RuntimeError):
        await h.post_trace("b7ad6b7169203399")
    assert h.service.in_flight == 0  # released in finally
    assert h.service.overloaded == 0


async def test_overload_applies_to_cloudevents_route(make_async_harness: Factory) -> None:
    h = make_async_harness(ingest=IngestSettings(max_in_flight=1))
    held = asyncio.create_task(h.post_trace())
    await _until(lambda: h.publisher.entered == 1)
    resp = await h.client.post(
        "/api/v1/ingest/events",
        content="{}",
        headers={"content-type": "application/cloudevents+json", **h.auth},
    )
    assert resp.status_code == 429
    assert resp.json()["reason"] == ReasonCode.INGEST_OVERLOADED
    h.publisher.release.set()
    assert (await held).status_code == 202


def test_settings_default_and_validation() -> None:
    assert IngestSettings().max_in_flight is None
    assert IngestSettings().publish_concurrency == 1
    with pytest.raises(ValidationError):
        IngestSettings(max_in_flight=0)
    with pytest.raises(ValidationError):
        IngestSettings(publish_concurrency=0)
