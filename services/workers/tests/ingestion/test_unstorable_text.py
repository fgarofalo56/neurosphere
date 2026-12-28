"""U+0000 in an event, and a store that refuses one document: neither may stop a partition."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.errors import InternalError, InvalidSchemaError
from neurosphere_workers.ingestion.models import NormalizedEvent, compute_doc_id
from neurosphere_workers.ingestion.pipeline import process_batch
from neurosphere_workers.ingestion.reasons import QuarantineReason

from .support import T0, Doc, Harness, raw_event, rich_cost, settings, telemetry_at

NUL = "\x00"


def _doc_id(doc: Doc) -> str:
    return compute_doc_id(doc["customer_id"], doc["source_id"], doc["event_id"])


async def _rejected_then_good(harness: Harness, bad: list[Any], template: Doc) -> None:
    good = telemetry_at(template, "evt-good", T0)
    batch = [*bad, raw_event(good, len(bad))]

    result = await process_batch(batch, harness.deps(), settings())

    assert result.quarantined == {QuarantineReason.INVALID_SCHEMA: len(bad)}
    assert (result.accepted, result.checkpoint) == (1, f"0:{len(bad)}")
    for sink in (harness.archive, harness.ledger):
        assert list(sink.effects) == [_doc_id(good)]
    assert len(harness.markers.marked) == 1
    assert [r.attempts for r in harness.quarantine.effects.values()] == [1] * len(bad)


async def test_nul_in_model_and_in_event_id(harness: Harness, template: Doc) -> None:
    in_model = telemetry_at(template, "evt-model", T0)
    in_model["model"] = f"a{NUL}b"
    in_id = telemetry_at(template, f"evt{NUL}id", T0)

    await _rejected_then_good(harness, [raw_event(in_model, 0), raw_event(in_id, 1)], template)


async def test_nul_in_a_key_and_in_a_nested_value(harness: Harness, template: Doc) -> None:
    in_key = telemetry_at(template, "evt-key", T0)
    in_key[f"ta{NUL}g"] = "x"
    nested = telemetry_at(template, "evt-nested", T0)
    nested["tool"] = {"tool_name": f"a{NUL}b", "external_tool_id": "t"}

    await _rejected_then_good(harness, [raw_event(in_key, 0), raw_event(nested, 1)], template)


async def test_nul_in_a_non_cost_event(harness: Harness, template: Doc) -> None:
    doc = telemetry_at(template, "evt-agent", T0)
    doc.update(span_kind="agent_run", token_breakdown=None, external_agent_id=f"a{NUL}b")

    await _rejected_then_good(harness, [raw_event(doc, 0)], template)


async def test_nul_in_a_cost_record(harness: Harness, template: Doc) -> None:
    cost = rich_cost()
    cost["cost_id"] = f"cost{NUL}1"

    await _rejected_then_good(harness, [raw_event(cost, 0, "cost")], template)


class _Refusing:
    """Wraps one fake and raises for one event id, as a store does for a value it cannot hold."""

    def __init__(self, inner: Any, method: str, error: Exception) -> None:
        self.inner = inner
        self.method = method
        self.error = error

    def __getattr__(self, name: str) -> Any:
        call = getattr(self.inner, name)
        if name != self.method:
            return call

        async def refuse(item: Any) -> Any:
            event_id = item.message.event_id if isinstance(item, NormalizedEvent) else item.event_id
            if event_id == "evt-refused":
                raise self.error
            return await call(item)

        return refuse


@pytest.mark.parametrize(
    ("store", "method"),
    [("archive", "write"), ("ledger", "accept"), ("markers", "mark_accepted")],
)
async def test_a_refused_document_is_quarantined_and_the_next_one_flows(
    harness: Harness, template: Doc, store: str, method: str, caplog: pytest.LogCaptureFixture
) -> None:
    refused = telemetry_at(template, "evt-refused", T0)
    refused["model"] = "canary-model"
    good = telemetry_at(template, "evt-good", T0)
    error = InvalidSchemaError("cannot store canary-model", reason="postgres_document_invalid")
    deps = harness.deps()
    setattr(deps, store, _Refusing(getattr(harness, store), method, error))

    result = await process_batch([raw_event(refused, 0), raw_event(good, 1)], deps, settings())

    assert result.quarantined == {QuarantineReason.INVALID_SCHEMA: 1}
    assert (result.accepted, result.checkpoint) == (1, "0:1")
    assert harness.quarantine.effects[_doc_id(refused)].attempts == 1
    assert [key.event_id for key in harness.markers.marked] == ["evt-good"]
    assert "postgres_document_invalid" in caplog.text
    assert "canary-model" not in caplog.text


async def test_any_other_store_failure_still_propagates(harness: Harness, template: Doc) -> None:
    refused = telemetry_at(template, "evt-refused", T0)
    deps = harness.deps()
    setattr(deps, "ledger", _Refusing(harness.ledger, "accept", InternalError("bug")))  # noqa: B010

    with pytest.raises(InternalError):
        await process_batch([raw_event(refused, 0)], deps, settings())

    assert not harness.quarantine.effects
    assert not harness.markers.marked
