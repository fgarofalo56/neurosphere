"""Issue #540: the domain-access pre-check of gateway_poll, billing_export and azure_monitor_ai."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any

import pytest
from neurosphere_core.errors import DependencyTransientError, ForbiddenError
from neurosphere_core.sources_status import (
    WORKER_DOMAIN_ACCESS_MISSING,
    ConnectorKind,
    InMemorySourceStatusRepository,
    SourceStatusRepository,
)
from neurosphere_workers.ingestion.scope_guard import ScopeGuardedTick
from neurosphere_workers.sources_status import RunObservation, StatusRecordingTick

CUSTOMER = "synthco"
FIN = "commercial:synthco:sandbox:domain:finance"
OPS = "commercial:synthco:sandbox:domain:operations"


class Scopes:
    def __init__(self, *allowed: str, error: Exception | None = None) -> None:
        self._scope = SimpleNamespace(allowed_domains=frozenset(allowed))
        self._error = error

    async def get(self) -> Any:
        if self._error is not None:
            raise self._error
        return self._scope


class Posts:
    """Stands in for a poller tick: counts the events it would post."""

    def __init__(self) -> None:
        self.calls = 0

    async def tick(self) -> None:
        self.calls += 1


def recording(
    kind: ConnectorKind, repo: SourceStatusRepository, tick: Callable[[], Awaitable[None]]
) -> StatusRecordingTick:
    async def build() -> SourceStatusRepository:
        return repo

    return StatusRecordingTick(
        kind, tick, lambda: RunObservation("ok", None), build, customer_id=CUSTOMER
    )


KINDS: tuple[ConnectorKind, ...] = ("gateway_poll", "billing_export", "azure_monitor_ai")


@pytest.mark.parametrize("kind", KINDS)
async def test_access_to_every_domain_runs_the_tick_and_records_ok(kind: ConnectorKind) -> None:
    repo = InMemorySourceStatusRepository()
    posts = Posts()
    guarded = ScopeGuardedTick(posts.tick, Scopes(FIN, OPS), [FIN, OPS])
    await recording(kind, repo, guarded)()
    assert posts.calls == 1
    stored = {s.kind: s for s in await repo.list(CUSTOMER)}
    assert stored[kind].state == "ok"


@pytest.mark.parametrize("kind", KINDS)
async def test_a_missing_domain_posts_nothing_and_records_the_reason(kind: ConnectorKind) -> None:
    repo = InMemorySourceStatusRepository()
    posts = Posts()
    guarded = ScopeGuardedTick(posts.tick, Scopes(FIN), [FIN, OPS])
    with pytest.raises(ForbiddenError):
        await recording(kind, repo, guarded)()
    assert posts.calls == 0
    stored = {s.kind: s for s in await repo.list(CUSTOMER)}
    assert stored[kind].state == "failed"
    assert stored[kind].reason == WORKER_DOMAIN_ACCESS_MISSING


@pytest.mark.parametrize("kind", KINDS)
async def test_an_unavailable_scope_provider_posts_nothing_and_never_invents_a_scope(
    kind: ConnectorKind,
) -> None:
    repo = InMemorySourceStatusRepository()
    posts = Posts()
    down = DependencyTransientError("scope unavailable", reason="scope_unavailable")
    guarded = ScopeGuardedTick(posts.tick, Scopes(error=down), [FIN])
    with pytest.raises(DependencyTransientError):
        await recording(kind, repo, guarded)()
    assert posts.calls == 0
    stored = {s.kind: s for s in await repo.list(CUSTOMER)}
    assert stored[kind].state == "failed"
    assert stored[kind].reason == "tick_error"  # not the access reason: the cause is unknown


async def test_the_scope_is_read_on_every_tick_so_a_later_grant_takes_effect() -> None:
    posts = Posts()
    scopes = Scopes()
    guarded = ScopeGuardedTick(posts.tick, scopes, [FIN])
    with pytest.raises(ForbiddenError):
        await guarded()
    scopes._scope = SimpleNamespace(allowed_domains=frozenset({FIN}))  # pyright: ignore[reportPrivateUsage]
    await guarded()
    assert posts.calls == 1
