"""PRP-109 item 4b (defect D2): captured records carry the agent identity of their event.

The capture pipeline stamps ``agent_id`` (the telemetry ``canonical_agent_id``) and an optional
``agent_version_id`` on the ``InteractionRecord`` only when each is a canonical id of the right
type in the event's own cloud and customer; anything else is stored as null and counted, never
a wrong id and never a failed capture. The policy finding reader then names the agent as the
violation subject. Synthetic ids only; the body is a generated canary.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.classification import DEFAULT_SET_VERSION
from neurosphere_core.governance.policy.readers.interactions import (
    InteractionFindingReaderAdapter,
)
from neurosphere_core.interactions import (
    CaptureAuditEvent,
    CaptureEvent,
    CapturePipeline,
    CaptureTarget,
    InMemoryInteractionStore,
    extract_body_parts,
)
from neurosphere_core.interactions.capture import owned_canonical_id
from neurosphere_core.scope import IdentityScope

from ._support import CUSTOMER, DOMAIN, canary

SOURCE = "otel-gateway"
AGENT = f"commercial:{CUSTOMER}:neurosphere:agent:support-bot"
VERSION = f"commercial:{CUSTOMER}:neurosphere:agent_version:support-bot-v1"


class _Audit:
    def __init__(self) -> None:
        self.events: list[CaptureAuditEvent] = []

    async def __call__(self, entry: CaptureAuditEvent) -> None:
        self.events.append(entry)


def _target() -> CaptureTarget:
    return CaptureTarget(
        policy_id="support-capture",
        policy_version=1,
        domain_id=DOMAIN,
        source_id=SOURCE,
        detector_set_version=DEFAULT_SET_VERSION,
        retention_days=30,
        max_per_minute=600,
    )


def _event(**overrides: Any) -> CaptureEvent:
    values: dict[str, Any] = {
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "domain_id": DOMAIN,
        "source_id": SOURCE,
        "event_id": "evt-" + uuid.uuid4().hex[:12],
        "correlation_id": "corr-" + uuid.uuid4().hex[:12],
        "occurred_at": "2026-11-20T10:15:00Z",
    }
    values.update(overrides)
    return CaptureEvent(**values)


def _body(text: str) -> Any:
    body = extract_body_parts({"data": {"prompt": text}})
    assert body is not None
    return body


async def _capture(
    store: InMemoryInteractionStore, event: CaptureEvent, *, text: str | None = None
) -> tuple[CapturePipeline, Any]:
    pipe = CapturePipeline(store)
    ref = await pipe.capture(_body(text or canary()), _target(), event, audit=_Audit())
    assert ref is not None
    record = await store.get_metadata(CUSTOMER, DOMAIN, _interaction_id(ref))
    assert record is not None
    return pipe, record


def _interaction_id(ref: Any) -> str:
    return str(ref.model_dump(mode="json")["interaction_id"])


def _ids(record: Any) -> tuple[Any, Any]:
    doc = record.model_dump(mode="json")
    return doc["agent_id"], doc["agent_version_id"]


async def test_a_captured_record_carries_the_events_agent_id(
    store: InMemoryInteractionStore,
) -> None:
    pipe, record = await _capture(store, _event(agent_id=AGENT))
    assert _ids(record) == (AGENT, None)
    assert pipe.stats.agent_id_rejected == 0
    assert pipe.stats.captured == 1


async def test_a_known_agent_version_is_carried_too(store: InMemoryInteractionStore) -> None:
    _pipe, record = await _capture(store, _event(agent_id=AGENT, agent_version_id=VERSION))
    assert _ids(record) == (AGENT, VERSION)


async def test_no_agent_on_the_event_is_null_and_not_counted(
    store: InMemoryInteractionStore,
) -> None:
    pipe, record = await _capture(store, _event())
    assert _ids(record) == (None, None)
    assert pipe.stats.agent_id_rejected == 0


@pytest.mark.parametrize(
    "agent_id",
    [
        pytest.param("commercial:other:neurosphere:agent:support-bot", id="foreign-customer"),
        pytest.param(f"government:{CUSTOMER}:neurosphere:agent:support-bot", id="foreign-cloud"),
        pytest.param(VERSION, id="wrong-type"),
        pytest.param(f"commercial:{CUSTOMER}:neurosphere:tool:search", id="tool-id"),
        pytest.param("support-bot", id="not-canonical"),
        pytest.param(f"commercial:{CUSTOMER}:neurosphere:agent:Bad Id", id="bad-grammar"),
        pytest.param(f"commercial:{CUSTOMER}:neurosphere:agent:" + "a" * 600, id="too-long"),
        pytest.param(AGENT + "\n", id="trailing-newline"),
    ],
)
async def test_a_foreign_or_invalid_agent_id_is_null_never_a_wrong_id(
    store: InMemoryInteractionStore, agent_id: str
) -> None:
    pipe, record = await _capture(store, _event(agent_id=agent_id))
    assert _ids(record) == (None, None)
    assert pipe.stats.agent_id_rejected == 1
    assert pipe.stats.captured == 1  # the capture itself is unaffected
    assert record.redaction_state != "redaction_failed"


async def test_a_foreign_version_id_is_dropped_while_the_agent_is_kept(
    store: InMemoryInteractionStore,
) -> None:
    foreign = "commercial:other:neurosphere:agent_version:support-bot-v1"
    pipe, record = await _capture(store, _event(agent_id=AGENT, agent_version_id=foreign))
    assert _ids(record) == (AGENT, None)
    assert pipe.stats.agent_id_rejected == 1
    assert pipe.stats.snapshot()["agent_id_rejected"] == 1


async def test_a_failed_capture_still_records_the_vetted_agent(
    store: InMemoryInteractionStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The index-only failure record carries the agent too (and the store failure is the only
    reason the capture failed)."""

    async def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("store unavailable")

    pipe = CapturePipeline(store)
    monkeypatch.setattr(store, "put", refuse)
    ref = await pipe.capture(_body(canary()), _target(), _event(agent_id=AGENT), audit=_Audit())
    assert ref is not None and ref.redaction_state == "redaction_failed"
    record = await store.get_metadata(CUSTOMER, DOMAIN, _interaction_id(ref))
    assert record is not None
    assert _ids(record) == (AGENT, None)


def test_owned_canonical_id_checks_type_cloud_and_customer() -> None:
    assert owned_canonical_id(AGENT, "commercial", CUSTOMER, "agent")
    assert not owned_canonical_id(AGENT, "government", CUSTOMER, "agent")
    assert not owned_canonical_id(AGENT, "commercial", "other", "agent")
    assert not owned_canonical_id(AGENT, "commercial", CUSTOMER, "agent_version")
    assert not owned_canonical_id(None, "commercial", CUSTOMER, "agent")
    assert not owned_canonical_id(42, "commercial", CUSTOMER, "agent")


def _scope() -> IdentityScope:
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": "commercial",
        "customer_id": CUSTOMER,
        "principal": {
            "principal_id": f"commercial:{CUSTOMER}:idp:person:p-0001",
            "principal_pseudonym": "p-0001",
            "principal_kind": "user",
        },
        "roles": [{"role": "viewer", "domain_ids": [DOMAIN]}],
        "allowed_domains": [DOMAIN],
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(b"p-0001").hexdigest(),
    }
    return IdentityScope._from_verified_contract(ContractScope.model_validate(payload))  # pyright: ignore[reportPrivateUsage]


async def test_the_policy_finding_reader_names_the_captured_agent_as_subject(
    store: InMemoryInteractionStore,
) -> None:
    """D2 end to end at unit level: before the fix a real capture had no subject, so a
    ``content_rule`` could never open a violation."""
    email = "ns.synthetic." + uuid.uuid4().hex[:8] + "@example.com"
    _pipe, with_agent = await _capture(store, _event(agent_id=AGENT), text=f"mail {email}")
    _pipe, without_agent = await _capture(store, _event(), text=f"mail {email}")
    categories = [c.category for c in with_agent.findings_summary or []]
    category = str(getattr(categories[0], "root", categories[0]))

    now = datetime.now(UTC)
    page = await InteractionFindingReaderAdapter(store).count_findings(
        _scope(),
        domain_ids=[DOMAIN],
        categories=[category],
        parts=[],
        start=now - timedelta(hours=1),
        end=now + timedelta(hours=1),
        limit=10,
    )
    assert [(c.subject_id, c.subject_type) for c in page.counts] == [(AGENT, "agent")]
    ids = page.counts[0].interaction_ids
    assert with_agent.interaction_id.root in ids
    assert without_agent.interaction_id.root not in ids  # no agent: still no subject
