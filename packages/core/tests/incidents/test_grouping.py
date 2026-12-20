"""Grouping, cooldown and race safety (PRP-132 AC2, AC8 at unit level)."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from neurosphere_core.incidents import (
    in_memory_incident_stores,
    mark_cleared,
    open_or_append,
    with_changes,
)
from neurosphere_core.incidents.models import format_ts

from .incident_world import AGENT_A, AGENT_B, DOMAIN_A, NOW, make_rule, signal

CUSTOMER = "acme"


async def test_first_signal_opens_one_incident_with_an_opened_entry() -> None:
    stores = in_memory_incident_stores()
    rule = make_rule()
    outcome = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v1")], NOW)
    assert outcome.kind == "opened"
    assert outcome.stored is not None
    incident = outcome.stored.incident
    assert incident.status.root == "open"
    assert incident.alert_rule_id is not None and incident.alert_rule_id.root == "violations"
    assert incident.subject_id is not None and incident.subject_id.root == AGENT_A
    assert incident.domain_id.root == DOMAIN_A
    assert incident.severity.root == "high"
    assert [link.ref.root for link in incident.links] == ["violation-v1"]
    assert incident.title == "Policy violation alert (rule violations)"
    assert outcome.stored.opened_notified is False
    entries = await stores.incidents.timeline(CUSTOMER, DOMAIN_A, incident.incident_id.root)
    assert [e.entry.entry_kind for e in entries] == ["opened"]


async def test_threshold_holds_back_an_incident_until_enough_signals() -> None:
    stores = in_memory_incident_stores()
    rule = make_rule(conditions={"min_severity": "low", "count_threshold": 3, "window_minutes": 60})
    first = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v1"), signal("v2")], NOW)
    assert first.kind == "unchanged"
    signals = [signal("v1"), signal("v2"), signal("v3")]
    assert (await open_or_append(stores.incidents, rule, AGENT_A, signals, NOW)).kind == "opened"


async def test_repeats_append_instead_of_opening_and_are_bounded() -> None:
    stores = in_memory_incident_stores()
    rule = make_rule()
    opened = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v0")], NOW)
    assert opened.stored is not None
    incident_id = opened.stored.incident.incident_id.root
    # The same occurrence again is not a repeat.
    same = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v0")], NOW)
    assert same.kind == "unchanged"
    later = NOW + timedelta(minutes=5)
    batch = [signal(f"x{i}", at=later) for i in range(60)]
    outcome = await open_or_append(stores.incidents, rule, AGENT_A, batch, later)
    assert outcome.kind == "appended"
    assert outcome.stored is not None
    assert outcome.stored.incident.incident_id.root == incident_id
    assert outcome.stored.incident.signal_count == 61
    assert outcome.stored.incident.last_signal_at.root == format_ts(later)
    entries = await stores.incidents.timeline(CUSTOMER, DOMAIN_A, incident_id, limit=500)
    repeats = [e.entry for e in entries if e.entry.entry_kind == "signal_repeated"]
    # 50 individual repeats plus ONE summary carrying the running count.
    assert len(repeats) == 51
    assert max(e.repeat_count or 0 for e in repeats) == 60
    more = [signal(f"y{i}", at=later) for i in range(5)]
    await open_or_append(stores.incidents, rule, AGENT_A, more, later)
    entries = await stores.incidents.timeline(CUSTOMER, DOMAIN_A, incident_id, limit=500)
    repeats = [e.entry for e in entries if e.entry.entry_kind == "signal_repeated"]
    assert len(repeats) == 51
    assert max(e.repeat_count or 0 for e in repeats) == 65


async def test_subjects_group_separately() -> None:
    stores = in_memory_incident_stores()
    rule = make_rule()
    a = await open_or_append(stores.incidents, rule, AGENT_A, [signal("a")], NOW)
    b = await open_or_append(stores.incidents, rule, AGENT_B, [signal("b", subject=AGENT_B)], NOW)
    assert a.kind == b.kind == "opened"
    assert a.stored is not None and b.stored is not None
    assert a.stored.incident.incident_id != b.stored.incident.incident_id


async def _resolve(stores, stored, at) -> None:  # type: ignore[no-untyped-def]
    resolved = with_changes(
        stored.incident,
        version=stored.incident.version + 1,
        status="resolved",
        resolved_at=format_ts(at),
    )
    await stores.incidents.replace(stored, resolved, if_match=stored.etag)


async def test_cooldown_then_a_new_incident_linked_to_the_previous() -> None:
    stores = in_memory_incident_stores()
    rule = make_rule(cooldown_minutes=15)
    opened = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v1")], NOW)
    assert opened.stored is not None
    first_id = opened.stored.incident.incident_id.root
    resolved_at = NOW + timedelta(minutes=1)
    await _resolve(stores, opened.stored, resolved_at)

    inside = resolved_at + timedelta(minutes=5)
    held = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v2", at=inside)], inside)
    assert held.kind == "cooldown"

    after = resolved_at + timedelta(minutes=16)
    # A signal observed BEFORE the resolve does not reopen anything.
    stale = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v0", at=NOW)], after)
    assert stale.kind == "unchanged"
    new = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v3", at=after)], after)
    assert new.kind == "opened"
    assert new.stored is not None
    assert new.stored.incident.incident_id.root != first_id
    assert new.stored.incident.previous_incident_id is not None
    assert new.stored.incident.previous_incident_id.root == first_id


async def test_two_racing_evaluators_open_exactly_one_incident() -> None:
    stores = in_memory_incident_stores()
    rule = make_rule()
    outcomes = await asyncio.gather(
        *(open_or_append(stores.incidents, rule, AGENT_A, [signal("v1")], NOW) for _ in range(5))
    )
    opened = [o for o in outcomes if o.kind == "opened"]
    assert len(opened) == 1
    listed = await stores.incidents.list_incidents(CUSTOMER, DOMAIN_A)
    assert len(listed) == 1


async def test_a_crash_after_the_claim_is_repaired_with_the_same_id() -> None:
    stores = in_memory_incident_stores()
    rule = make_rule()
    from neurosphere_core.incidents import group_key, incident_id_for

    key = group_key("violations", AGENT_A)
    await stores.incidents.create_group(
        CUSTOMER, DOMAIN_A, key, "violations", AGENT_A, incident_id_for(key, 1)
    )
    outcome = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v1")], NOW)
    assert outcome.kind == "opened"
    assert outcome.stored is not None
    assert outcome.stored.incident.incident_id.root == incident_id_for(key, 1)


async def test_cleared_is_recorded_once_and_never_resolves() -> None:
    stores = in_memory_incident_stores()
    rule = make_rule()
    opened = await open_or_append(stores.incidents, rule, AGENT_A, [signal("v1")], NOW)
    assert opened.stored is not None
    assert await mark_cleared(stores.incidents, opened.stored, NOW) is True
    current = await stores.incidents.get(
        CUSTOMER, DOMAIN_A, opened.stored.incident.incident_id.root
    )
    assert current is not None
    assert current.incident.status.root == "open"
    assert await mark_cleared(stores.incidents, current, NOW) is False
    entries = await stores.incidents.timeline(CUSTOMER, DOMAIN_A, current.incident.incident_id.root)
    assert [e.entry.entry_kind for e in entries].count("signal_cleared") == 1
