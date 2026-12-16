"""PRP-111 criterion 9: the six metadata-only guards hold for SDK, OTLP tool and gateway traffic.

Each test runs per source (``sdk``, ``otlp_tool``, ``gateway``) and per mode: capture ON (an
approved active policy for the source and domain) and OFF (the same adapter attached, the stored
setting off). Each scenario sends one interaction that is captured, one whose key wrap fails and,
for the SDK, one posted by a client that never asked for a scope. Every part carries ``nscanary``
canaries and a credential-shaped value.
"""

from __future__ import annotations

import copy
import functools
import gzip
import json
import secrets
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from neurosphere_core.audit import to_siem_event, verify_chain
from neurosphere_core.audit.content_guard import assert_metadata_only
from neurosphere_core.payload import find_body_fields
from neurosphere_workers.archive.serialize import build_blob, redact_record
from neurosphere_workers.ingestion.reasons import QuarantineReason
from neurosphere_workers.quarantine import BlobQuarantineSink
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from . import source_rig as r

SCHEMA_ROOT = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "schemas"
TELEMETRY_SCHEMA_ID = "https://neurosphere.invalid/schemas/telemetry/v1/telemetry-event.schema.json"


@pytest.fixture(
    params=[(s, m) for s in r.SOURCES for m in r.CAPTURE_MODES], ids=lambda p: "-".join(p)
)
async def scenario(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> r.Scenario:
    source, mode = request.param
    return await r.run_scenario(source, tmp_path, monkeypatch, capture_on=mode == "capture_on")


@functools.cache
def _schema_registry() -> Registry:
    resources: list[tuple[str, Resource[Any]]] = []
    for path in sorted(SCHEMA_ROOT.glob("*/v*/*.schema.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        resources.append((doc["$id"], Resource.from_contents(doc, DRAFT202012)))
    return Registry().with_resources(resources)


def _schema_errors(doc: Any) -> list[str]:
    validator = Draft202012Validator({"$ref": TELEMETRY_SCHEMA_ID}, registry=_schema_registry())
    return [error.message for error in validator.iter_errors(doc)]


def _assert_capture_ran(s: r.Scenario) -> None:
    """ON really captured (and really failed one wrap); OFF stored and audited nothing."""
    states = r.published_states(s.edge)
    snap = s.edge.snapshot()
    # ``not_required``: the SDK replaced the credentials before sending, the edge found nothing.
    assert states.count("redacted") + states.count("not_required") == s.captured
    assert states.count("redaction_failed") == s.failed
    assert snap["captured"] == s.captured
    if s.capture_on:
        assert snap["capture_failed"] == {"key_wrap_failed": 1}
        assert len(s.edge.blobs) == s.captured
        assert {d["capture_source"] for d in s.edge.documents} == {
            {"sdk": "edge_push", "otlp_tool": "otlp_attributes", "gateway": "gateway_log"}[s.source]
        }
    else:
        assert set(states) == {None}
        assert s.edge.documents == []
        assert s.edge.blobs == {}
        assert s.edge.audit.drafts == []
    if s.source == "sdk":
        reasons = [o.reason for o in s.outcomes]
        expected = ["captured", "edge_failed"] if s.capture_on else ["no_policy", "no_policy"]
        assert reasons == expected


# --- guard 1: contract ----------------------------------------------------------------------------


async def test_contract_accepts_published_events_and_rejects_any_body(scenario: r.Scenario) -> None:
    _assert_capture_ran(scenario)
    for message in scenario.edge.messages:
        event = json.loads(message.to_bytes())["data"]
        errors = _schema_errors(event)
        assert errors == []
        mark = scenario.issued.canary()
        top_errors = _schema_errors({**copy.deepcopy(event), "prompt": mark})
        assert top_errors != []
        base_ref = event["payload_ref"] or {
            "pointer": "interaction:x",
            "redaction_state": "redacted",
        }
        for key in ("text", "response", "prompt", "content", "arguments"):
            with_ref = copy.deepcopy(event)
            with_ref["payload_ref"] = {**base_ref, key: mark}
            ref_errors = _schema_errors(with_ref)
            assert ref_errors != [], key


# --- guard 2: edge (event bus, responses, wire, stored content) -----------------------------------


async def test_edge_messages_and_answers_are_content_free(scenario: r.Scenario) -> None:
    _assert_capture_ran(scenario)
    edge = scenario.edge
    assert len(edge.published) == scenario.messages
    for raw in edge.published:
        fields = find_body_fields(json.loads(raw))
        assert fields == []
        r.assert_no_leak(raw.decode(), scenario.probes, "a published hub message")
    r.assert_no_leak("\n".join(edge.responses), scenario.probes, "an HTTP answer")

    if scenario.source == "sdk":
        wire = edge.wire_text()
        # Credentials are redacted in the agent process, before anything is sent.
        r.assert_no_leak(wire, scenario.issued.credentials, "the SDK wire")
        prefix = scenario.credential[: r.CREDENTIAL_PREFIX_CHARS]
        assert prefix not in wire
        if not scenario.capture_on:
            # No scope, no content: only the scope question went out.
            assert edge.wire is not None
            assert {path for path, _ in edge.wire.requests} == {"/api/v1/ingest/capture-scope"}
            r.assert_no_leak(wire, scenario.probes, "the SDK wire with capture off")

    if scenario.capture_on:
        stored = "\n".join(await edge.stored_contents())
        assert stored != ""
        r.assert_no_leak(stored, scenario.issued.credentials, "stored content")
        assert scenario.credential[: r.CREDENTIAL_PREFIX_CHARS] not in stored
        assert "[[ns-redacted:" in stored
        # Stored only encrypted: no canary in a blob or an index document.
        blobs = b"\n".join(edge.blobs.values()).decode("latin-1")
        r.assert_no_leak(blobs, scenario.probes, "an encrypted content blob")
        r.assert_no_leak(json.dumps(edge.documents), scenario.probes, "an index document")


# --- guards 3 and 4: worker pipeline and quarantine -----------------------------------------------


async def test_worker_accepts_events_and_quarantines_bodies(scenario: r.Scenario) -> None:
    _assert_capture_ran(scenario)
    published = scenario.edge.published
    smuggled = r.with_body(published[0], scenario.issued, scenario.credential)

    result, sinks = await r.run_worker([*published, smuggled])

    assert result.accepted == len(published)
    assert result.quarantined == {QuarantineReason.BODY_FIELD_PRESENT: 1}
    (record,) = sinks.quarantine.effects.values()
    assert record.payload is not None
    payload_fields = find_body_fields(record.payload)
    assert payload_fields == []
    r.assert_no_leak(record.model_dump_json(), scenario.probes, "the quarantine record")

    container = r.FakeBlobContainer()
    await BlobQuarantineSink(container).write(record)
    (blob,) = container.blobs.values()
    r.assert_no_leak(blob.decode(), scenario.probes, "the quarantine blob")
    r.assert_no_leak(json.dumps(container.metadata), scenario.probes, "blob metadata")
    for event in sinks.ledger.effects.values():
        r.assert_no_leak(event.model_dump_json(), scenario.probes, "a ledger event")


# --- guard 5: archive -----------------------------------------------------------------------------


async def test_archive_record_is_content_free(scenario: r.Scenario) -> None:
    _assert_capture_ran(scenario)
    _result, sinks = await r.run_worker(scenario.edge.published)
    events = list(sinks.archive.effects.values())
    assert len(events) == len(scenario.edge.published)
    key = secrets.token_bytes(32)
    for event in events:
        record = redact_record(event.model_dump(mode="json"), key)
        fields = find_body_fields(record)
        assert fields == []
        r.assert_no_leak(json.dumps(record), scenario.probes, "an archive record")
        blob = build_blob(event, key)
        r.assert_no_leak(gzip.decompress(blob.data).decode(), scenario.probes, "an archive blob")


# --- guard 6: audit seal and SIEM -----------------------------------------------------------------


async def test_audit_records_are_metadata_only_sealed_and_siem_clean(scenario: r.Scenario) -> None:
    _assert_capture_ran(scenario)
    edge = scenario.edge
    drafts = edge.audit.drafts
    records = await edge.audit_records()
    if not scenario.capture_on:
        assert drafts == []
        assert records == []
        return
    operations = sorted(draft.operation for _chain, draft in drafts)
    expected = ["interaction.capture"] * scenario.captured + ["interaction.capture_dropped"]
    assert operations == sorted(expected)
    for chain_id, draft in drafts:
        assert chain_id == r.chain_of(edge.domain)
        assert_metadata_only(draft.model_dump(mode="json"))
        r.assert_no_leak(draft.model_dump_json(), scenario.probes, "an audit draft")
    verification = verify_chain(records, chain_id=r.chain_of(edge.domain))
    assert verification.ok
    for record in records:
        document = record.model_dump(mode="json")
        assert_metadata_only(document)
        r.assert_no_leak(json.dumps(document), scenario.probes, "a sealed audit record")
        r.assert_no_leak(json.dumps(to_siem_event(record)), scenario.probes, "a SIEM event")
