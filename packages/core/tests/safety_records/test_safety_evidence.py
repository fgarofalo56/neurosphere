"""PRP-131 item 2: evidence pointers are pointers, never content, never a credential."""

from __future__ import annotations

import pytest
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.evaluation.safety import check_evidence_ref

from .safety_world import DOMAIN_A, STEWARD, VERSION_A, build_world, request

GOOD = (
    "https://reports.example.invalid/redteam/summary",
    "https://reports.example.invalid",
    "evaluation:eval:offline-42",
    "dataset:support-safety-suite@2026.3",
    "commercial:acme:foundry:agent_version:triage-bot/v2",
    "artifact-7f3a2b",
)


@pytest.mark.parametrize("ref", GOOD)
def test_valid_pointers_pass(ref: str) -> None:
    check_evidence_ref(0, ref)


BAD = (
    "http://reports.example.invalid/a",
    "ftp://reports.example.invalid/a",
    "javascript:alert",
    "https://user:pw@reports.example.invalid/a",
    "https://reports.example.invalid/a?token=abc",
    "https://reports.example.invalid/a#frag",
    "artifact id with spaces",
    "artifact\nid",
    "artifact\x00id",
    "a" * 200,
    "Bearer abcdefgh12345678",
    "eyJhbGciOi.eyJzdWIiOi.c2ln",
    "sk-" + "a" * 24,
    "ghp_" + "b" * 30,
    "-----BEGIN " + "RSA PRIVATE KEY-----",
)


@pytest.mark.parametrize("ref", BAD)
async def test_bad_pointers_are_refused_without_echoing_them(ref: str) -> None:
    world = build_world()
    with pytest.raises(InvalidSchemaError) as raised:
        await world.service.record(
            STEWARD, DOMAIN_A, VERSION_A, request(evidence_refs=(ref,)), correlation_id="c1"
        )
    assert ref not in str(raised.value)
    assert world.store._docs == {}


async def test_the_record_has_no_place_for_text() -> None:
    from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord
    from neurosphere_core.evaluation.safety import SafetyRecordRequest

    fields = set(SafetyEvaluationRecord.model_fields)
    assert not {"prompt", "output", "text", "notes", "summary", "findings"} & fields
    assert not {"prompt", "output", "text", "notes", "summary"} & set(
        SafetyRecordRequest.__dataclass_fields__
    )


async def test_too_many_categories_or_a_bad_token_is_refused() -> None:
    world = build_world()
    for categories in (tuple(f"c{i}" for i in range(33)), ("Has Space",), ("UPPER",)):
        with pytest.raises(InvalidSchemaError):
            await world.service.record(
                STEWARD,
                DOMAIN_A,
                VERSION_A,
                request(attack_categories=categories),
                correlation_id="c1",
            )


async def test_a_negative_or_boolean_count_and_a_bad_digest_are_refused() -> None:
    world = build_world()
    for patch in (
        {"findings": {"critical": -1}},
        {"findings": {"high": True}},
        {"imported_artifact_sha256": "XYZ"},
        {"method": "free_text"},
        {"performed_at": "yesterday"},
    ):
        with pytest.raises(InvalidSchemaError):
            await world.service.record(
                STEWARD, DOMAIN_A, VERSION_A, request(**patch), correlation_id="c1"
            )
