"""PRP-114 criteria 1-3: the decision API reveals nothing about subjects a producer may not ask
about, and nothing about policies beyond ids.

* An agent of another customer, another cloud, a source the producer does not hold, or one that
  does not exist gets the SAME 403 ``subject_not_permitted`` body (only the correlation id
  differs), after the same single catalog read.
* An id shaped like one of the producer's own sources gets the same ``audit`` /
  ``agent_not_registered`` answer whether or not such an agent exists (retired or never
  registered), so the answer is no existence oracle.
* An unknown or wrong credential gets the ingest edge's own 401 body.
* No response or error carries rule parameters, display names, document URLs, another domain's
  policy or subject ids, or the request's model and asset values.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from decide_api_harness import (  # pyright: ignore[reportMissingImports]
    AGENT,
    ASSET,
    FINANCE,
    FINANCE_AGENT,
    FINANCE_ASSET,
    FINANCE_TOOL,
    FOREIGN_SOURCE_AGENT,
    RETIRED_AGENT,
    body,
    build_world,
    edge,
)

pytestmark = pytest.mark.anyio

_VARYING = ("correlation_id", "decision_id", "decided_at")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _stable(response: Any) -> dict[str, Any]:
    document = response.json()
    return {k: v for k, v in document.items() if k not in _VARYING}


NOT_PERMITTED = [
    pytest.param("commercial:other-co:src-support:agent:support-bot", id="other-customer"),
    pytest.param("government:acme:src-support:agent:support-bot", id="other-cloud"),
    pytest.param(FOREIGN_SOURCE_AGENT, id="source-not-held-same-domain"),
    pytest.param(FINANCE_AGENT, id="source-not-held-other-domain"),
    pytest.param("commercial:acme:src-other:agent:ghost", id="unknown-other-source"),
]


async def test_every_not_permitted_case_has_one_body() -> None:
    world = await build_world()
    e = edge(world)
    bodies = []
    for case in NOT_PERMITTED:
        agent = case.values[0]
        answer = e.post(body(agent_id=agent))
        assert answer.status_code == 403, (case.id, answer.text)
        assert agent not in answer.text
        bodies.append(_stable(answer))
    assert all(b == bodies[0] for b in bodies)
    assert bodies[0]["reason"] == "subject_not_permitted"


async def test_each_not_permitted_case_reads_the_catalog_once() -> None:
    world = await build_world()
    e = edge(world)
    for case in NOT_PERMITTED:
        before = world.domains.calls
        e.post(body(agent_id=case.values[0]))
        # One domain listing per call: the same path for every case.
        assert world.domains.calls == before + 1, case.id


async def test_own_source_ids_answer_alike_whether_or_not_the_agent_exists() -> None:
    world = await build_world()
    e = edge(world)
    retired = e.post(body(agent_id=RETIRED_AGENT))
    ghost = e.post(body(agent_id="commercial:acme:src-support:agent:never-was"))
    assert retired.status_code == ghost.status_code == 200
    assert _stable(retired) == _stable(ghost)
    assert retired.json()["reason_codes"] == ["agent_not_registered"]


async def test_unknown_credential_gets_the_ingest_401_body() -> None:
    world = await build_world()
    e = edge(world)
    decide = e.post(body(), who="nobody")
    ingest = e.client.post(
        "/api/v1/ingest/events", content=b"{}", headers={"Content-Type": "application/json"}
    )
    assert decide.status_code == ingest.status_code == 401
    strip = ("correlation_id", "instance")
    assert {k: v for k, v in decide.json().items() if k not in strip} == {
        k: v for k, v in ingest.json().items() if k not in strip
    }


async def test_answers_carry_ids_only() -> None:
    world = await build_world()
    world.set_mode("enforce")
    e = edge(world)
    request = body(
        model={"model_name": "planted-model-31", "model_version": None, "deployment_id": None},
        tool_id=FINANCE_TOOL,
        data_asset_ids=[ASSET, FINANCE_ASSET],
        request_ref="ref-planted",
    )
    answer = e.post(request)
    assert answer.status_code == 200
    document = answer.json()
    assert document["effect"] == "deny"
    for match in document["matches"]:
        assert set(match) == {"policy_id", "policy_version", "rule_id", "rule_kind", "effect"}
    text = json.dumps(document)
    for planted in (
        "planted-model-31",  # the request's model
        "gpt-4o",  # the rule's allowed model (a parameter)
        "Support governance",  # display name
        "document_url",
        "finance-models",  # another domain's policy
        FINANCE,
        FINANCE_TOOL,
        FINANCE_ASSET,
        ASSET,
        "ref-planted",
    ):
        assert planted not in text, planted
    assert "subject_out_of_scope_2" in document["reason_codes"]


async def test_errors_never_echo_the_request() -> None:
    world = await build_world()
    e = edge(world)
    planted = {**body(agent_id=AGENT), "environment": "planted-env-55", "extra": "planted-x"}
    answer = e.post(planted)
    assert answer.status_code == 422
    assert "planted" not in answer.text
