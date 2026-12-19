"""PRP-120 AC9: no token, Authorization header or vendor response body reaches a log line, the
connector status document, an audit record or a stored catalog document."""

from __future__ import annotations

import logging

import pytest
from connector_runner_role.connector_runner_support import (  # pyright: ignore[reportMissingImports]
    audit_text,
)
from neurosphere_core.catalog.protocol import EntityFilter
from neurosphere_core.paging import PageRequest
from projections_labels.labels_world import (  # pyright: ignore[reportMissingImports]
    BLOB,
    CUSTOMER,
    FAKE_TOKEN,
    SQL,
    LabelWorld,
)

FORBIDDEN = (FAKE_TOKEN, "Bearer ", "SYNTHETIC-BODY")


async def _everything(world: LabelWorld) -> str:
    parts: list[str] = [audit_text(world)]
    status = await world.statuses.get(CUSTOMER, "purview-a")
    if status is not None:
        parts.append(status.model_dump_json())
    scope = await world.scopes.get()
    page = await world.catalog.list_entities(
        scope, EntityFilter(entity_types=["grounding_source"]), PageRequest(page_size=200)
    )
    parts.extend(e.model_dump_json() for e in page.items)
    return "\n".join(parts)


@pytest.mark.parametrize(
    "status",
    [{}, {"search": 403}, {"search": 500}, {"lineage": 500}],
    ids=["ok", "search-403", "search-500", "lineage-500"],
)
async def test_nothing_secret_or_vendor_body_is_stored_or_logged(
    status: dict[str, int], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    world = LabelWorld()
    await world.source("blob", BLOB)
    await world.source("sql", SQL)
    world.account.status = status
    await world.run()
    assert world.account.requests, "the connector made no vendor call"
    text = await _everything(world) + caplog.text
    for needle in FORBIDDEN:
        assert needle not in text, needle
    assert all(
        r.headers.get("Authorization") == f"Bearer {FAKE_TOKEN}" for r in world.account.requests
    )


async def test_a_credential_failure_message_never_reaches_the_status(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    world = LabelWorld()
    await world.source("blob", BLOB)
    world.credential_ok = False  # the fake factory raises with the token text in its message
    await world.run()
    assert FAKE_TOKEN not in await _everything(world) + caplog.text
