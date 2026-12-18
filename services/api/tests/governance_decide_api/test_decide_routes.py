"""POST /api/v1/governance/decide over the factory app (PRP-114 item 2, criteria 1, 2 and 4)."""

from __future__ import annotations

import pytest
from decide_api_harness import (  # pyright: ignore[reportMissingImports]
    AGENT,
    FINANCE_AGENT,
    build_world,
    edge,
)
from decide_api_harness import body as request_body  # pyright: ignore[reportMissingImports]
from neurosphere_api.governance.decide.models import FAILURE_MODE_HEADER
from neurosphere_core.cloud.profile import CloudName

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def test_registered_producer_gets_a_decision_and_the_failure_mode_header() -> None:
    world = await build_world()
    answer = edge(world).post(request_body())
    assert answer.status_code == 200, answer.text
    assert answer.json()["effect"] == "audit"
    assert answer.headers[FAILURE_MODE_HEADER] == "fail_open"


async def test_no_or_bad_credential_is_401() -> None:
    world = await build_world()
    e = edge(world)
    assert e.post(request_body(), who="nobody").status_code == 401
    bad = e.post(request_body(), who="nobody", Authorization="Bearer prod-support.wrong")
    assert bad.status_code == 401


async def test_credential_is_checked_before_the_body_is_read() -> None:
    world = await build_world()
    assert edge(world).post(b"{not json", who="nobody").status_code == 401


async def test_another_clouds_producer_is_refused() -> None:
    world = await build_world()
    e = edge(world, cloud=CloudName.GOVERNMENT)
    answer = e.post(request_body())
    assert answer.status_code == 403
    assert answer.json()["reason"] == "cloud_mismatch"


async def test_component_off_is_503_capability_unavailable() -> None:
    answer = edge(None).post(request_body())
    assert answer.status_code == 503
    assert answer.json()["reason"] == "capability_unavailable"


async def test_wrong_media_type_and_malformed_body_never_echo() -> None:
    world = await build_world()
    e = edge(world)
    media = e.post(request_body(), **{"Content-Type": "text/plain"})
    assert (media.status_code, media.json()["reason"]) == (422, "unsupported_media_type")
    planted = '{"schema_version": "1.2.0", "decision_point": "sdk", "zz": "planted-value-9"}'
    broken = e.post(planted)
    assert (broken.status_code, broken.json()["reason"]) == (422, "invalid_decision_request")
    assert "planted-value-9" not in broken.text


async def test_oversized_body_is_refused_as_ingest_does() -> None:
    world = await build_world()
    big = request_body(request_ref="r" * 64)
    big["padding"] = "x" * 40_000
    answer = edge(world).post(big)
    assert (answer.status_code, answer.json()["reason"]) == (422, "body_too_large")


async def test_not_held_agent_is_403_subject_not_permitted() -> None:
    world = await build_world()
    answer = edge(world).post(request_body(agent_id=FINANCE_AGENT))
    assert answer.status_code == 403
    assert answer.json()["reason"] == "subject_not_permitted"
    assert FINANCE_AGENT not in answer.text


async def test_rate_limit_is_429_with_retry_after_and_leaves_ingest_alone() -> None:
    world = await build_world(rate_per_minute=1)
    e = edge(world)
    assert e.post(request_body()).status_code == 200
    limited = e.post(request_body())
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1
    # The ingest edge keeps its own bucket: an event post is not refused for rate.
    ingest = e.client.post(
        "/api/v1/ingest/events",
        content=b"{}",
        headers={"Content-Type": "application/json", **e.auth["prod-support"]},
    )
    assert ingest.status_code != 429


async def test_fail_open_header_is_accepted_and_counted() -> None:
    world = await build_world()
    e = edge(world)
    answer = e.post(request_body(agent_id=AGENT), **{"X-NS-Guard-Fail-Open": "3"})
    assert answer.status_code == 200
    rows = world.counters.for_customer("commercial", "acme")
    assert rows[0].fail_open_reported == 3
