"""Reopen keeps one open incident per (rule, subject) (PRP-132 clarification 4)."""

from __future__ import annotations

import pytest
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.errors import StaleVersionError
from neurosphere_core.incidents import IncidentStores, in_memory_incident_stores, open_or_append
from neurosphere_core.incidents.models import group_key
from neurosphere_core.incidents.service import IncidentService
from neurosphere_core.incidents.store import IncidentStore

from .incident_world import AGENT_A, DOMAIN_A, Clock, make_rule, make_scope, signal

CUSTOMER = "acme"
STEWARD = make_scope("c", [("domain_steward", [DOMAIN_A])])
KEY = group_key("violations", AGENT_A)


def _service(stores: IncidentStores, clock: Clock) -> IncidentService:
    return IncidentService(stores, AuditRepository(InMemoryAuditStore()), clock=clock)


async def _status(stores: IncidentStores, incident_id: str) -> str:
    stored = await stores.incidents.get(CUSTOMER, DOMAIN_A, incident_id)
    assert stored is not None
    return stored.incident.status.root


async def _etag(stores: IncidentStores, incident_id: str) -> str:
    stored = await stores.incidents.get(CUSTOMER, DOMAIN_A, incident_id)
    assert stored is not None
    return stored.etag


async def _open_and_resolve(stores: IncidentStores, service: IncidentService, clock: Clock) -> str:
    rule = make_rule(cooldown_minutes=15)
    opened = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v1")], clock())
    assert opened.stored is not None
    first = opened.stored.incident.incident_id.root
    clock.advance(minutes=1)
    await service.move(STEWARD, first, "resolve", if_match=opened.stored.etag, correlation_id="r")
    return first


async def test_reopen_of_a_superseded_incident_is_409_and_stays_resolved() -> None:
    stores = in_memory_incident_stores()
    clock = Clock()
    service = _service(stores, clock)
    first = await _open_and_resolve(stores, service, clock)
    clock.advance(minutes=20)
    rule = make_rule(cooldown_minutes=15)
    new = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v2", at=clock())], clock())
    assert new.kind == "opened" and new.stored is not None
    second = new.stored.incident.incident_id.root
    etag = await _etag(stores, first)
    with pytest.raises(StaleVersionError) as caught:
        await service.move(STEWARD, first, "reopen", if_match=etag, correlation_id="c1")
    assert caught.value.reason == "incident_superseded"
    assert await _status(stores, first) == "resolved"
    assert await _status(stores, second) == "open"


async def test_reopen_of_the_current_incident_still_works() -> None:
    stores = in_memory_incident_stores()
    clock = Clock()
    service = _service(stores, clock)
    first = await _open_and_resolve(stores, service, clock)
    etag = await _etag(stores, first)
    reopened = await service.move(STEWARD, first, "reopen", if_match=etag, correlation_id="c1")
    assert reopened.incident.status.root == "open"
    # The evaluator now appends to the reopened incident instead of opening a second one.
    clock.advance(minutes=20)
    rule = make_rule(cooldown_minutes=15)
    later = await open_or_append(
        stores.incidents, rule, AGENT_A, [signal("v2", at=clock())], clock()
    )
    assert later.kind == "appended"
    assert later.stored is not None and later.stored.incident.incident_id.root == first


async def test_an_advance_that_lands_during_the_reopen_rolls_it_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An evaluator that read the group and the still-resolved incident before the reopen's
    incident write advances the group before the reopen's group touch."""
    stores = in_memory_incident_stores()
    clock = Clock()
    service = _service(stores, clock)
    first = await _open_and_resolve(stores, service, clock)
    racing: list[str] = []
    original_replace = IncidentStore.replace

    async def replace_then_race(self, stored, incident, **kwargs):  # type: ignore[no-untyped-def]
        result = await original_replace(self, stored, incident, **kwargs)
        if not racing and incident.status.root == "open":
            group = await self.get_group(CUSTOMER, DOMAIN_A, KEY)
            assert group is not None
            racing.append((await self.advance_group(group, f"inc-{KEY}-2")).incident_id)
        return result

    etag = await _etag(stores, first)
    monkeypatch.setattr(IncidentStore, "replace", replace_then_race)
    with pytest.raises(StaleVersionError) as caught:
        await service.move(STEWARD, first, "reopen", if_match=etag, correlation_id="c1")
    assert caught.value.reason == "incident_superseded"
    assert racing == [f"inc-{KEY}-2"]
    assert await _status(stores, first) == "resolved"
    entries = await stores.incidents.timeline(CUSTOMER, DOMAIN_A, first)
    moves = [e.entry for e in entries if e.entry.entry_kind == "status_changed"]
    assert [m.status_to.root for m in moves if m.status_to is not None] == ["resolved"]
