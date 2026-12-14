"""Alert, incident and ticket reference contracts (PRP-110 item 6).

AlertRule, Incident, IncidentTimelineEntry and TicketRef (new ``incidents/v1`` area), the
``ticket_create`` action kind and the nine notification event classes. Rules the generated Pydantic
model drops (``uniqueItems``, if/then) are pinned inline against the JSON Schema. Nothing here
diffs against the v1 baseline snapshot.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from typing import Any, get_args

import pytest
from contract_support import (
    SCHEMA_ROOT,
    iter_subschemas,
    load_json,
    load_schema,
    model_for,
    reachable_from,
    schema_errors,
)
from neurosphere_connector.manifest import WriteAction
from neurosphere_core.compliance.claims import scan_for_claims
from pydantic import ValidationError
from test_governance_a_guards import (
    CONTENT_SCHEMAS,
    CUSTOMER_AUTHORED_LONG,
    governance_credential_findings,
    guard_name_findings,
)

RULE = "incidents/v1/alert-rule.schema.json"
INCIDENT = "incidents/v1/incident.schema.json"
ENTRY = "incidents/v1/incident-timeline-entry.schema.json"
TICKET = "incidents/v1/ticket-ref.schema.json"
NEW_SCHEMAS = (RULE, INCIDENT, ENTRY, TICKET)
TITLES = {
    RULE: "AlertRule",
    INCIDENT: "Incident",
    ENTRY: "IncidentTimelineEntry",
    TICKET: "TicketRef",
}
EXAMPLES = SCHEMA_ROOT / "incidents" / "v1" / "examples"
NEW_EXAMPLE_FILES = sorted(EXAMPLES.glob("*/*.json"))
NEW_EXAMPLE_FILES = [p for p in NEW_EXAMPLE_FILES if p.name != "manifest.json"]
OPEN_ENDED = "open-ended: readers must tolerate unknown values"
PERSON = "commercial:contoso:entra:person:p-" + "0123456789abcdef" * 4
MANIFEST = "connectors/v1/connector-manifest.schema.json"
SUBSCRIPTION = "notifications/v1/notification-subscription.schema.json"


def _ex(name: str) -> dict[str, Any]:
    return copy.deepcopy(load_json(EXAMPLES / "valid" / name))


def _rule() -> dict[str, Any]:
    return _ex("alert-rule.high-severity-violations.json")


def _incident() -> dict[str, Any]:
    return _ex("incident.acknowledged.json")


def _entry() -> dict[str, Any]:
    return _ex("incident-timeline-entry.status-changed.json")


def _repeat() -> dict[str, Any]:
    return _ex("incident-timeline-entry.signal-repeated.json")


def _ticket() -> dict[str, Any]:
    return _ex("ticket-ref.github-issue.json")


def _errors(rel: str, doc: Any) -> list[Any]:
    return list(schema_errors(rel, doc))


def _both_reject(rel: str, doc: Any) -> None:
    assert _errors(rel, doc)
    with pytest.raises(ValidationError):
        model_for(rel).model_validate(doc)


def _strings(node: Any) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


# ------------------------------------------------------------------ shape, titles, examples


@pytest.mark.parametrize("rel", NEW_SCHEMAS)
def test_titles_and_closed_objects(rel: str) -> None:
    schema = load_schema(rel)
    assert schema["title"] == TITLES[rel]
    for sub in iter_subschemas(schema):
        if sub.node.get("type") == "object" or "properties" in sub.node:
            if not sub.under_conditional:
                assert sub.node.get("additionalProperties") is False, (rel, sub.pointer)
    for name, node in schema.get("$defs", {}).items():
        assert node.get("title"), (rel, name)


def test_ticket_ref_is_a_fragment_without_schema_version() -> None:
    assert "schema_version" not in load_schema(TICKET)["properties"]
    for rel in (RULE, INCIDENT, ENTRY):
        assert "schema_version" in load_schema(rel)["required"]


@pytest.mark.parametrize(
    ("rel", "factory"),
    [
        (RULE, _rule),
        (INCIDENT, _incident),
        (ENTRY, _entry),
        (ENTRY, _repeat),
        (TICKET, _ticket),
    ],
)
def test_valid_examples_validate_in_both_models(rel: str, factory: Any) -> None:
    doc = factory()
    assert not _errors(rel, doc)
    model_for(rel).model_validate(doc)


@pytest.mark.parametrize("rel", NEW_SCHEMAS)
def test_no_guard_name_or_credential_like_property(rel: str) -> None:
    assert guard_name_findings(load_schema(rel)) == []
    findings = governance_credential_findings(rel)
    # ticket_key is named by the PRP: it is an issue reference, bound to an exact pattern.
    assert [f for f in findings if "ticket_key" not in str(f)] == []


def test_ticket_key_is_the_only_credential_like_name_and_is_pattern_bound() -> None:
    props = load_schema(TICKET)["properties"]
    assert props["ticket_key"]["pattern"] == "^[A-Za-z0-9#._/-]{1,128}$"


# ------------------------------------------------------------------ content and ids only


@pytest.mark.parametrize("rel", [INCIDENT, ENTRY, TICKET, RULE])
def test_no_schema_reaches_the_content_schemas(rel: str) -> None:
    assert not (set(reachable_from(rel)) & CONTENT_SCHEMAS)


@pytest.mark.parametrize("rel", NEW_SCHEMAS)
def test_no_ref_names_a_content_schema(rel: str) -> None:
    text = repr(load_schema(rel))
    assert "redacted-content" not in text
    assert "content-envelope" not in text


@pytest.mark.parametrize("rel", [INCIDENT, ENTRY])
@pytest.mark.parametrize(
    "name", ["content", "text", "prompt", "response", "body", "messages", "output", "payload"]
)
def test_captured_content_fields_are_refused(rel: str, name: str) -> None:
    doc = _incident() if rel == INCIDENT else _entry()
    doc[name] = "x"
    _both_reject(rel, doc)


def test_note_is_pinned_customer_authored_text() -> None:
    assert (ENTRY.removeprefix(""), "/properties/note") in CUSTOMER_AUTHORED_LONG
    note = load_schema(ENTRY)["properties"]["note"]
    assert note["maxLength"] == 2000
    assert "customer-authored" in note["description"].lower()
    doc = _entry()
    doc["note"] = "x" * 2000
    assert not _errors(ENTRY, doc)
    doc["note"] = "x" * 2001
    _both_reject(ENTRY, doc)


# ------------------------------------------------------------------ wording (PRP-56 scanner)


def test_there_are_new_examples_to_scan() -> None:
    assert len(NEW_EXAMPLE_FILES) == 9


@pytest.mark.parametrize("path", NEW_EXAMPLE_FILES, ids=lambda p: p.name)
def test_no_example_string_states_a_claim(path: Any) -> None:
    for text in _strings(load_json(path)):
        assert scan_for_claims(text) == [], (path.name, text)
        lowered = text.lower()
        for word in ("compliant", "certified"):
            assert word not in lowered, (path.name, text)


@pytest.mark.parametrize("rel", NEW_SCHEMAS)
def test_no_title_or_description_states_a_claim(rel: str) -> None:
    for sub in iter_subschemas(load_schema(rel)):
        for key in ("title", "description"):
            text = sub.node.get(key)
            if isinstance(text, str):
                assert scan_for_claims(text) == [], (rel, sub.pointer, text)
                assert "compliant" not in text.lower()
                assert "certified" not in text.lower()


# ------------------------------------------------------------------ TicketRef


@pytest.mark.parametrize(
    "url",
    [
        "https://github.example.invalid/o/r/issues/42?token=abc",
        "https://github.example.invalid/o/r/issues/42#frag",
        "https://user@github.example.invalid/o/r/issues/42",
        "https://user:pw@github.example.invalid/o/r/issues/42",
        "http://github.example.invalid/o/r/issues/42",
        "https://github.example.invalid/o r",
        "",
    ],
)
def test_ticket_url_refuses_query_fragment_userinfo_and_plain_http(url: str) -> None:
    doc = _ticket()
    doc["url"] = url
    _both_reject(TICKET, doc)


def test_ticket_url_accepts_a_plain_https_link() -> None:
    doc = _ticket()
    doc["url"] = "https://tracker.example.invalid:8443/browse/PROJ-1/"
    assert not _errors(TICKET, doc)


def test_ticket_key_pattern_and_system() -> None:
    for good in ("example-org/example-repo#42", "PROJ-123", "INC0012345"):
        doc = _ticket()
        doc["ticket_key"] = good
        assert not _errors(TICKET, doc)
    for bad in ("", "a b", "x" * 129, "a?b", "a@b"):
        doc = _ticket()
        doc["ticket_key"] = bad
        _both_reject(TICKET, doc)
    for system in ("github_issues", "servicenow", "jira"):
        doc = _ticket()
        doc["system"] = system
        assert not _errors(TICKET, doc)
    doc = _ticket()
    doc["system"] = "trello"
    _both_reject(TICKET, doc)


def test_ticket_ids_must_be_uuids_and_all_fields_required() -> None:
    for name in ("intent_id", "audit_id"):
        doc = _ticket()
        doc[name] = "not-a-uuid"
        _both_reject(TICKET, doc)
    for name in load_schema(TICKET)["required"]:
        doc = _ticket()
        del doc[name]
        _both_reject(TICKET, doc)
    doc = _ticket()
    doc["title"] = "Example"
    _both_reject(TICKET, doc)


# ------------------------------------------------------------------ AlertRule


def test_rule_delta_fields() -> None:
    doc = _rule()
    del doc["cooldown_minutes"]
    assert model_for(RULE).model_validate(doc).cooldown_minutes == 15  # type: ignore[attr-defined]
    for value in (0, 1441, 1.5, "15"):
        doc = _rule()
        doc["cooldown_minutes"] = value
        _both_reject(RULE, doc)
    for value in (1, 1440):
        doc = _rule()
        doc["cooldown_minutes"] = value
        assert not _errors(RULE, doc)
    doc = _rule()
    del doc["severity"]
    _both_reject(RULE, doc)
    doc["severity"] = "urgent"
    _both_reject(RULE, doc)


def test_rule_severity_reuses_policy_severity() -> None:
    props = load_schema(RULE)["properties"]
    assert props["severity"]["$ref"].endswith("policy-definition.schema.json#/$defs/severity")
    cond = load_schema(RULE)["$defs"]["conditions"]["properties"]
    assert cond["min_severity"]["$ref"].endswith("policy-definition.schema.json#/$defs/severity")


@pytest.mark.parametrize(
    ("key", "good", "bad"),
    [
        ("count_threshold", (1, 1000), (0, 1001)),
        ("window_minutes", (1, 10080), (0, 10081)),
    ],
)
def test_rule_condition_ranges(key: str, good: tuple[int, ...], bad: tuple[int, ...]) -> None:
    for value in good:
        doc = _rule()
        doc["conditions"][key] = value
        assert not _errors(RULE, doc)
    for value in bad:
        doc = _rule()
        doc["conditions"][key] = value
        _both_reject(RULE, doc)


RULE_SOURCE_FOR = {
    "policy_ids": "policy_violation",
    "recommendation_kinds": "recommendation",
    "control_ids": "control_failure",
}


def test_rule_condition_list_limits() -> None:
    for key, limit, item in (
        ("policy_ids", 32, "policy-{i}"),
        ("recommendation_kinds", 16, "kind_{i}"),
        ("control_ids", 32, "control.{i}"),
    ):
        doc = _rule()
        doc["source"] = RULE_SOURCE_FOR[key]
        for other in RULE_SOURCE_FOR:
            doc["conditions"][other] = []
        doc["conditions"][key] = [item.format(i=i) for i in range(limit)]
        assert not _errors(RULE, doc)
        doc["conditions"][key].append(item.format(i=limit))
        _both_reject(RULE, doc)
        doc["conditions"][key] = ["dup", "dup"]
        assert _errors(RULE, doc)  # uniqueItems, inline


def test_rule_lists_default_to_empty() -> None:
    doc = _rule()
    for key in ("policy_ids", "recommendation_kinds", "control_ids"):
        del doc["conditions"][key]
    assert not _errors(RULE, doc)
    cond = model_for(RULE).model_validate(doc).conditions  # type: ignore[attr-defined]
    assert cond.policy_ids == []
    assert cond.control_ids == []


def test_rule_enums_and_open_ended_source() -> None:
    props = load_schema(RULE)["properties"]
    assert OPEN_ENDED in props["source"]["description"].lower()
    assert props["source"]["enum"] == [
        "policy_violation",
        "budget_threshold",
        "recommendation",
        "control_failure",
        "capture_failure",
    ]
    assert props["on_match"]["enum"] == ["notify", "open_incident", "notify_and_open_incident"]
    for key in ("source", "on_match"):
        doc = _rule()
        doc[key] = "page_someone"
        _both_reject(RULE, doc)


def test_rule_carries_no_recipient_field_and_the_partition() -> None:
    for key in ("recipients", "emails", "channel_ids", "addresses"):
        doc = _rule()
        doc[key] = []
        _both_reject(RULE, doc)
    for key in ("cloud", "customer_id", "domain_id", "version", "enabled"):
        doc = _rule()
        del doc[key]
        _both_reject(RULE, doc)


# ------------------------------------------------------------------ Incident


def test_incident_delta_fields() -> None:
    for key in ("subject_id", "last_signal_at", "signal_count"):
        doc = _incident()
        del doc[key]
        _both_reject(INCIDENT, doc)
    doc = _incident()
    del doc["previous_incident_id"]
    assert not _errors(INCIDENT, doc)
    assert model_for(INCIDENT).model_validate(doc).previous_incident_id is None  # type: ignore[attr-defined]
    doc["previous_incident_id"] = "inc-2026-11-0007"
    assert not _errors(INCIDENT, doc)
    doc["previous_incident_id"] = "has space"
    _both_reject(INCIDENT, doc)
    doc = _incident()
    doc["subject_id"] = None
    assert not _errors(INCIDENT, doc)
    doc["subject_id"] = "not a canonical id"
    _both_reject(INCIDENT, doc)


@pytest.mark.parametrize("count", [0, -1, 1.5, "2", None])
def test_signal_count_is_at_least_one(count: Any) -> None:
    doc = _incident()
    doc["signal_count"] = count
    _both_reject(INCIDENT, doc)


def test_signal_count_of_one_is_valid() -> None:
    doc = _incident()
    doc["signal_count"] = 1
    assert not _errors(INCIDENT, doc)


def test_incident_status_and_severity_sets() -> None:
    for status in ("open", "acknowledged", "mitigated", "resolved", "closed"):
        doc = _incident()
        doc["status"] = status
        if status in ("resolved", "closed"):
            doc["resolved_at"] = "2026-12-05T11:00:00Z"
        assert not _errors(INCIDENT, doc), status
    for key, bad in (("status", "reopened"), ("severity", "urgent")):
        doc = _incident()
        doc[key] = bad
        _both_reject(INCIDENT, doc)
    props = load_schema(INCIDENT)["properties"]
    assert props["severity"]["$ref"].endswith("policy-definition.schema.json#/$defs/severity")


@pytest.mark.parametrize("status", ["resolved", "closed"])
def test_resolved_incident_carries_resolved_at_inline(status: str) -> None:
    doc = {**_incident(), "status": status, "resolved_at": None}
    assert _errors(INCIDENT, doc)
    doc["resolved_at"] = "2026-12-05T11:00:00Z"
    assert not _errors(INCIDENT, doc)
    model_for(INCIDENT).model_validate(doc)


def test_reopened_incident_may_keep_earlier_timestamps() -> None:
    """A reopen returns the incident to open; acknowledged_at and resolved_at stay as history."""
    doc = {**_incident(), "status": "open", "resolved_at": "2026-12-05T11:00:00Z"}
    assert not _errors(INCIDENT, doc)


def test_incident_list_bounds() -> None:
    link = {"link_kind": "audit_record", "ref": "audit-1"}
    doc = _incident()
    doc["links"] = [link] * 100
    assert not _errors(INCIDENT, doc)
    doc["links"] = [link] * 101
    _both_reject(INCIDENT, doc)
    doc = _incident()
    doc["affected_entity_ids"] = [f"commercial:contoso:foundry:agent:a{i}" for i in range(101)]
    _both_reject(INCIDENT, doc)
    doc["affected_entity_ids"] = ["commercial:contoso:foundry:agent:a"] * 2
    assert _errors(INCIDENT, doc)  # uniqueItems, inline
    doc = _incident()
    doc["ticket_refs"] = [_ticket()] * 8
    assert not _errors(INCIDENT, doc)
    doc["ticket_refs"] = [_ticket()] * 9
    _both_reject(INCIDENT, doc)


def test_incident_link_kinds_and_refs() -> None:
    kinds = load_schema(INCIDENT)["$defs"]["link"]["properties"]["link_kind"]
    assert OPEN_ENDED in kinds["description"].lower()
    assert kinds["enum"] == [
        "policy_violation",
        "recommendation",
        "interaction_record",
        "audit_record",
        "map_node",
        "action_intent",
        "control",
        "budget",
    ]
    for bad in ({"link_kind": "email", "ref": "x"}, {"link_kind": "control", "ref": "has space"}):
        doc = _incident()
        doc["links"] = [bad]
        _both_reject(INCIDENT, doc)


def test_incident_ticket_refs_are_validated_as_ticket_refs() -> None:
    doc = _incident()
    doc["ticket_refs"][0]["url"] = "https://x.example.invalid/a?b=c"
    _both_reject(INCIDENT, doc)


def test_incident_title_owner_and_text_bounds() -> None:
    doc = _incident()
    doc["title"] = "x" * 200
    assert not _errors(INCIDENT, doc)
    for bad in ("", "x" * 201, "line one" + chr(10) + "line two"):
        doc["title"] = bad
        _both_reject(INCIDENT, doc)
    doc = _incident()
    doc["owner_id"] = "alice@contoso.com"
    _both_reject(INCIDENT, doc)
    doc["owner_id"] = None
    assert not _errors(INCIDENT, doc)
    doc = _incident()
    doc["correlation_id"] = "has space"
    _both_reject(INCIDENT, doc)


# ------------------------------------------------------------------ IncidentTimelineEntry


def test_entry_kinds_include_the_new_signal_kinds() -> None:
    prop = load_schema(ENTRY)["properties"]["entry_kind"]
    assert OPEN_ENDED in prop["description"].lower()
    assert prop["enum"] == [
        "opened",
        "status_changed",
        "linked",
        "owner_changed",
        "note",
        "ticket_created",
        "notification_sent",
        "action_proposed",
        "action_executed",
        "signal_repeated",
        "signal_cleared",
    ]


def test_entry_carries_the_partition_fields() -> None:
    for key in ("cloud", "customer_id", "domain_id", "repeat_count"):
        doc = _entry()
        del doc[key]
        _both_reject(ENTRY, doc)


@pytest.mark.parametrize("count", [0, -1, 1.5, "2", True])
def test_repeat_count_is_at_least_one_or_null(count: Any) -> None:
    doc = _repeat()
    doc["repeat_count"] = count
    assert _errors(ENTRY, doc)


def test_repeat_count_only_belongs_to_signal_repeated_inline() -> None:
    assert not _errors(ENTRY, _repeat())
    model_for(ENTRY).model_validate(_repeat())
    doc = _repeat()
    doc["repeat_count"] = None  # a repeat before summarising has no counter yet
    assert not _errors(ENTRY, doc)
    doc = {**_entry(), "repeat_count": 3}
    assert _errors(ENTRY, doc)
    for kind in ("signal_cleared", "opened", "note"):
        doc = {**_entry(), "entry_kind": kind, "status_from": None, "status_to": None}
        assert not _errors(ENTRY, doc), kind
        assert _errors(ENTRY, {**doc, "repeat_count": 2}), kind


def test_signal_cleared_is_a_valid_system_entry() -> None:
    doc = {
        **_entry(),
        "entry_kind": "signal_cleared",
        "actor_id": None,
        "status_from": None,
        "status_to": None,
        "ref": "violation-0002",
    }
    assert not _errors(ENTRY, doc)
    model_for(ENTRY).model_validate(doc)


def test_status_change_names_both_statuses_inline() -> None:
    assert not _errors(ENTRY, _entry())
    for key in ("status_from", "status_to"):
        assert _errors(ENTRY, {**_entry(), key: None}), key
    doc = {**_entry(), "status_to": "reopened"}
    _both_reject(ENTRY, doc)


def test_entry_actor_ref_and_ids() -> None:
    doc = _entry()
    doc["actor_id"] = None
    assert not _errors(ENTRY, doc)
    doc["actor_id"] = "bob@contoso.com"
    _both_reject(ENTRY, doc)
    doc = _entry()
    doc["ref"] = "x" * 257
    _both_reject(ENTRY, doc)
    doc = _entry()
    doc["incident_id"] = "has space"
    _both_reject(ENTRY, doc)


# ------------------------------------------------------------------ ticket_create and event classes


def test_ticket_create_follows_lineage_push_in_manifest_and_sdk() -> None:
    actions = load_schema(MANIFEST)["$defs"]["write_support"]["properties"]["actions"]
    schema_enum = actions["items"]["enum"]
    assert schema_enum[-2:] == ["lineage_push", "ticket_create"]
    assert list(get_args(WriteAction)) == schema_enum


NEW_EVENT_CLASSES = [
    "incident_opened",
    "incident_status_changed",
    "attestation_due",
    "attestation_overdue",
    "ticket_created",
    "shadow_ai_detected",
    "budget_projection_exceeds_limit",
    "budget_not_evaluable",
    "sdk_guard_fail_open_reported",
]


def test_notification_event_classes_gain_the_nine_in_order() -> None:
    event = load_schema(SUBSCRIPTION)["$defs"]["event_class"]
    assert event["enum"][-9:] == NEW_EVENT_CLASSES
    assert event["enum"][-10] == "channel_delivery_failed"
    assert len(event["enum"]) == len(set(event["enum"]))
    assert OPEN_ENDED in event["description"].lower()


def test_a_subscription_can_select_every_event_class() -> None:
    """The cap tracks the enum (16 before PRP-110): a subscription to everything stays valid."""
    schema = load_schema("notifications/v1/notification-subscription.schema.json")
    classes = schema["$defs"]["event_class"]["enum"]
    assert schema["properties"]["event_classes"]["maxItems"] == len(classes) == 25
