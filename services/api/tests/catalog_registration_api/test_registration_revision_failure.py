"""PRP-76 item 2: a failed revision write never fails the entity write; it is a reason-coded
warning, a visible gap and a counter."""

from __future__ import annotations

from typing import Any

import pytest
from authz.authz_helpers import FINANCE  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    STEWARD_FINANCE,
    VIEWER,
    agent_doc,
    agent_id,
)
from neurosphere_api.catalog import service as catalog_service
from neurosphere_api.catalog.dependencies import WARNING_HEADER
from neurosphere_core.catalog.revisions import InMemoryRevisionStore
from neurosphere_core.errors import DependencyTransientError, RateLimitedError
from registration_support import (  # pyright: ignore[reportMissingImports]
    VERSIONS,
    make_registered_api,
)


class FlakyStore(InMemoryRevisionStore):
    """Fails the appends whose ordinal is in ``fail_on`` (1-based), with ``error``."""

    def __init__(self, fail_on: set[int], error: Exception) -> None:
        super().__init__()
        self.fail_on = fail_on
        self.error = error
        self.attempts = 0

    async def append(self, scope: Any, revision: Any) -> Any:
        self.attempts += 1
        if self.attempts in self.fail_on:
            raise self.error
        return await super().append(scope, revision)


class CounterSpy:
    def __init__(self) -> None:
        self.added: list[tuple[int, dict[str, Any]]] = []

    def add(self, amount: int, attributes: dict[str, Any] | None = None) -> None:
        self.added.append((amount, attributes or {}))


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> CounterSpy:
    counter = CounterSpy()
    monkeypatch.setattr(catalog_service, "_REVISION_FAILURES", counter)
    return counter


@pytest.mark.parametrize(
    "error",
    [
        DependencyTransientError("down", reason="catalog_revisions_unavailable"),
        RateLimitedError(1, reason="catalog_revisions_throttled"),
        RuntimeError("anything else"),
    ],
)
def test_create_succeeds_with_warning_when_the_store_fails(
    error: Exception, spy: CounterSpy
) -> None:
    reg = make_registered_api(store=FlakyStore({1}, error))
    created = reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("w", FINANCE))
    assert created.status_code == 201, created.text
    assert created.headers[WARNING_HEADER] == "revision_write_failed"
    assert reg.api.stored(agent_id("w")) is not None  # the entity write stands
    assert len(spy.added) == 1
    assert spy.added[0][0] == 1
    # The history shows the entity as reconstructed: nothing was stored, nothing invented.
    listed = reg.api.h.client.get(
        VERSIONS, params={"entity_id": agent_id("w")}, headers=reg.api.h.auth(VIEWER)
    )
    assert listed.json()["items"][0]["reconstructed"] is True


def test_update_failure_leaves_a_gap_and_counts(spy: CounterSpy) -> None:
    reg = make_registered_api(store=FlakyStore({2}, RuntimeError("boom")))
    reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("g", FINANCE))
    entity_id = agent_id("g")
    stored = reg.api.stored(entity_id)
    assert stored is not None
    updated = reg.api.put(
        STEWARD_FINANCE,
        f"/entities/{entity_id}",
        agent_doc("g", FINANCE, tags=["t"]),
        stored.etag.root,
    )
    assert updated.status_code == 200
    assert updated.headers[WARNING_HEADER] == "revision_write_failed"
    again = reg.api.stored(entity_id)
    assert again is not None
    third = reg.api.put(
        STEWARD_FINANCE,
        f"/entities/{entity_id}",
        agent_doc("g", FINANCE, tags=["t", "u"]),
        again.etag.root,
    )
    assert third.status_code == 200
    assert WARNING_HEADER not in third.headers  # the store is healthy again
    assert len(spy.added) == 1
    listed = reg.api.h.client.get(
        VERSIONS, params={"entity_id": entity_id}, headers=reg.api.h.auth(VIEWER)
    ).json()
    assert [i["revision"]["entity_version"] for i in listed["items"]] == [3, 1]
    assert listed["gaps"] == [2]


def test_healthy_store_has_no_warning(spy: CounterSpy) -> None:
    reg = make_registered_api()
    created = reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("ok", FINANCE))
    assert created.status_code == 201
    assert WARNING_HEADER not in created.headers
    assert spy.added == []


def test_without_a_store_nothing_is_written_and_nothing_changes(spy: CounterSpy) -> None:
    reg = make_registered_api(store=None)
    created = reg.api.post(STEWARD_FINANCE, "/entities", agent_doc("n", FINANCE))
    assert created.status_code == 201
    assert WARNING_HEADER not in created.headers
    assert spy.added == []
