"""PRP-89 item 6: the vendor-neutral audit search default of a non-Azure target."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import neurosphere_core.platform.registry as registry_module
import pytest
from neurosphere_api.audit import export as export_module
from neurosphere_api.audit.access import SearchFilters
from neurosphere_api.audit.search import collect
from neurosphere_api.audit.search_store import (
    MAX_SCAN_PER_CHAIN,
    AuditSearchStore,
    RepositoryAuditSearchStore,
    SearchPosition,
    position_of,
)
from neurosphere_api.runtime.backends import (
    ApiBackendContext,
    ApiBackendRegistry,
    ApiBackends,
    ApiPortName,
    select_backends,
)
from neurosphere_api.runtime.backends.azure import AZURE_API_FACTORIES
from neurosphere_core.audit import InMemoryAuditStore, StoredTail, TailPointer
from neurosphere_core.audit.chain import format_timestamp
from neurosphere_core.cloud import Settings
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import PortName

TARGET = DeploymentTarget.KUBERNETES


def _select(monkeypatch: pytest.MonkeyPatch, **ports: Any) -> ApiBackends:
    """The selection with one adapter package that registers ``ports``."""

    def register(registry: ApiBackendRegistry) -> None:
        for name, factory in ports.items():
            port: Any = PortName[name] if name in PortName.__members__ else ApiPortName[name]
            registry.register(TARGET, port, factory)

    entry = SimpleNamespace(name="fake", load=lambda: register)
    monkeypatch.setattr(registry_module, "entry_points", lambda *, group: [entry])
    return select_backends(Settings(env="local", platform=TARGET))


def _context(**options: Any) -> ApiBackendContext:
    settings = Settings(env="local", platform=TARGET)
    return ApiBackendContext(
        settings=settings,
        platform_profile=settings.platform_profile,
        environ={},
        options=options,
    )


def test_the_search_store_reads_the_targets_audit_store(monkeypatch: pytest.MonkeyPatch) -> None:
    store, seen = InMemoryAuditStore(), []

    def audit_store(ctx: Any) -> object:
        seen.append(dict(ctx.options))
        return store

    backends = _select(monkeypatch, audit_store=audit_store)
    search = backends.create(ApiPortName.audit_search_store, _context(container="audit"))
    assert isinstance(search, RepositoryAuditSearchStore)
    assert isinstance(search, AuditSearchStore)
    assert search._repository._store is store  # pyright: ignore[reportPrivateUsage]
    assert seen == [{"container": "audit"}]  # the adapter decides whether the name is its own


def test_options_are_strict_and_a_refused_container_stays_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def audit_store(ctx: Any) -> object:
        raise PortUnavailableError("fakestore_config", "not my container")

    backends = _select(monkeypatch, audit_store=audit_store)
    with pytest.raises(TypeError, match="contaner"):
        backends.create(ApiPortName.audit_search_store, _context(contaner="audit"))
    with pytest.raises(PortUnavailableError) as caught:
        backends.create(ApiPortName.audit_search_store, _context(container="elsewhere"))
    assert caught.value.reason == "fakestore_config"


def test_a_target_with_its_own_search_store_keeps_it(monkeypatch: pytest.MonkeyPatch) -> None:
    backends = _select(
        monkeypatch,
        audit_store=lambda ctx: InMemoryAuditStore(),
        audit_search_store=lambda ctx: "its own",
    )
    assert backends.create(ApiPortName.audit_search_store, _context()) == "its own"


def test_no_audit_store_means_no_default(monkeypatch: pytest.MonkeyPatch) -> None:
    backends = _select(monkeypatch, policy_store=lambda ctx: "policy")
    assert [port for port in (*PortName, *ApiPortName) if backends.supports(port)] == [
        PortName.policy_store
    ]


def test_azure_keeps_its_own_factory() -> None:
    backends = select_backends(Settings(env="local"))
    factories = backends._view._factories  # type: ignore[attr-defined]
    search = ApiPortName.audit_search_store
    assert factories[search] is AZURE_API_FACTORIES[search]


# -- a chain longer than the default scan cap ------------------------------------------------------

CHAIN = "contoso.domain-retail"
START = datetime(2026, 12, 1, tzinfo=UTC)
#: The oldest records are the only ones of this operation, so every match lies past the cap.
OLD_OPERATION, OLD = "policy.assign", 600
LENGTH = MAX_SCAN_PER_CHAIN + OLD
_EXAMPLE = (
    Path(__file__).resolve().parents[4]
    / "packages/contracts/schemas/audit/v1/examples/valid/audit-record.after-succeeded.json"
)


class _LongChain:
    """The read side of an ``AuditStore`` whose records are made on demand, one per second."""

    def __init__(self) -> None:
        self._template = json.loads(_EXAMPLE.read_text(encoding="utf-8"))
        self.ranges: list[tuple[int, int]] = []

    async def read_tail(self, chain_id: str) -> StoredTail:
        tail = TailPointer(
            chain_id=chain_id, sequence=LENGTH - 1, record_hash=self._template["record_hash"]
        )
        return StoredTail(tail, "etag")

    async def query_range(self, chain_id: str, start: int, stop: int) -> list[dict[str, Any]]:
        self.ranges.append((start, stop))
        return [
            {
                **self._template,
                "chain_id": chain_id,
                "sequence": sequence,
                "recorded_at": format_timestamp(START + timedelta(seconds=sequence)),
                "operation": OLD_OPERATION if sequence < OLD else "action.execute",
            }
            for sequence in range(start, min(stop, LENGTH))
        ]


def _long_chain(monkeypatch: pytest.MonkeyPatch) -> tuple[_LongChain, AuditSearchStore]:
    chain = _LongChain()
    backends = _select(monkeypatch, audit_store=lambda ctx: chain)
    search = backends.create(ApiPortName.audit_search_store, _context(container="audit"))
    assert isinstance(search, AuditSearchStore)
    return chain, search


def _filters(since: datetime = START, operation: str | None = OLD_OPERATION) -> SearchFilters:
    return SearchFilters(since=since, until=START + timedelta(days=1), operation=operation)


async def test_paging_reaches_the_first_record_of_a_chain_past_the_default_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _chain, search = _long_chain(monkeypatch)
    found: list[int] = []
    before: SearchPosition | None = None
    more = True
    while more:
        page, more = await collect(
            search, {"retail": CHAIN}, _filters().filter, before=before, limit=250
        )
        assert page, "a page before the last one was empty"
        found += [record.sequence for _domain, record in page]
        before = position_of(page[-1][1])
    assert found == list(range(OLD - 1, -1, -1))


async def test_an_export_holds_every_match_past_the_default_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``truncated`` is false only because nothing is missing."""
    _chain, search = _long_chain(monkeypatch)
    rows, truncated = await export_module._gather_rows(  # pyright: ignore[reportPrivateUsage]
        search, {"retail": CHAIN}, _filters()
    )
    assert [record.sequence for _domain, record in rows] == list(range(OLD - 1, -1, -1))
    assert truncated is False


async def test_the_since_filter_still_ends_the_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    chain, search = _long_chain(monkeypatch)
    recent = _filters(since=START + timedelta(seconds=LENGTH - 10), operation=None)
    found = await search.search(CHAIN, recent.filter, before=None, limit=100)
    assert len(found) == 10
    assert len(chain.ranges) == 1
