"""Evidence pointers over HTTP (PRP-131 item 2): pointers only, never content or a credential."""

from __future__ import annotations

import pytest

from cards_api.cards_api_support import (  # pyright: ignore[reportMissingImports]
    FINANCE,
    STEWARD,
    VERSION,
    VIEWER,
    CardsWorld,
    body,
    build,
    records,
)


@pytest.fixture
def cw() -> CardsWorld:
    return build()


GOOD = (
    ["https://reports.example.invalid/redteam/summary"],
    ["https://reports.example.invalid"],
    ["artifact-7f3a2b"],
    ["evaluation:eval:offline-42", "dataset:support-safety-suite@2026.3"],
    ["commercial:contoso:foundry:agent_version:support-bot/v3"],
    [],
)


@pytest.mark.parametrize("refs", GOOD)
def test_valid_pointers_are_stored(cw: CardsWorld, refs: list[str]) -> None:
    response = cw.post(STEWARD, records(FINANCE, VERSION), body(evidence_refs=refs))
    assert response.status_code == 201, response.text
    assert response.json()["evidence_refs"] == refs


BAD = (
    "http://reports.example.invalid/a",
    "ftp://reports.example.invalid/a",
    "javascript:alert(1)",
    "file:///etc/passwd",
    "https://user:hunter2@reports.example.invalid/a",
    "https://reports.example.invalid/a?sig=abcdefghijklmnopqrstuvwxyz",
    "https://reports.example.invalid/a#section",
    "https://reports.example.invalid/a b",
    "two words",
    "artifact\nid",
    "artifact\x00id",
    "x" * 300,
    "Bearer abcdefghij1234",
    "sk-" + "a1" * 14,
    "ghp_" + "Z9" * 15,
    "eyJhbGciOiJI.eyJzdWIiOiIx.c2lnbmF0dXJl",
)


@pytest.mark.parametrize("ref", BAD)
def test_bad_pointers_are_refused_and_never_echoed(cw: CardsWorld, ref: str) -> None:
    response = cw.post(STEWARD, records(FINANCE, VERSION), body(evidence_refs=[ref]))
    assert response.status_code == 422
    assert ref not in response.text
    assert cw.get(VIEWER, records(FINANCE, VERSION)).json()["items"] == []


def test_too_many_pointers_or_categories_are_refused(cw: CardsWorld) -> None:
    refs = [f"artifact-{i}" for i in range(51)]
    assert cw.post(STEWARD, records(FINANCE, VERSION), body(evidence_refs=refs)).status_code == 422
    cats = [f"c{i}" for i in range(33)]
    assert (
        cw.post(STEWARD, records(FINANCE, VERSION), body(attack_categories=cats)).status_code == 422
    )


@pytest.mark.parametrize(
    "patch",
    [
        {"attack_categories": ["Has Space"]},
        {"attack_categories": ["UPPER"]},
        {"tool_ref": "Not A Token"},
        {"performed_at": "yesterday"},
        {"performed_by": "not-a-person"},
        {"imported_artifact_sha256": "abc"},
        {"method": "free_text"},
        {"dataset": {"dataset_id": "UPPER", "dataset_version": "1"}},
        {"idempotency_key": "short"},
    ],
)
def test_other_strings_are_tokens_or_hashes_only(cw: CardsWorld, patch: dict[str, object]) -> None:
    assert cw.post(STEWARD, records(FINANCE, VERSION), body(**patch)).status_code == 422


def test_a_dataset_hash_and_tool_are_kept_as_given(cw: CardsWorld) -> None:
    digest = "a" * 64
    response = cw.post(
        STEWARD,
        records(FINANCE, VERSION),
        body(
            imported_artifact_sha256=digest,
            dataset={"dataset_id": "support-safety-suite", "dataset_version": "2026.3"},
        ),
    )
    assert response.status_code == 201, response.text
    assert response.json()["imported_artifact_sha256"] == digest
    assert response.json()["dataset"] == {
        "dataset_id": "support-safety-suite",
        "dataset_version": "2026.3",
    }
