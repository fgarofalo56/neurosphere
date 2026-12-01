"""Leak proofs for the catalog registration read routes (PRP-76 item 7).

A two-domain world (finance, operations) where each domain holds an agent with two stored
revisions and a telemetry-created draft. For the versions and undeclared routes (and the
completeness counts that sit beside them) the suite proves an out-of-scope entity or revision is
indistinguishable from one that does not exist (status, body, counts), that no entity, revision or
domain id of the unreadable domain reaches a body, the audit chain or the logs, and that a caller
holding BOTH domains does see it (so the absence is the scope, not an empty fixture).
"""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from neurosphere_core.auth.scope import PolicyRoleAssignment, Role

from .test_catalog_registration import (
    COMPLETENESS,
    FIN_AGENT,
    FIN_DRAFT,
    FIN_FRAGMENTS,
    FIN_ID,
    MISSING_AGENT,
    OPS_AGENT,
    OPS_DRAFT,
    OPS_ID,
    UNDECLARED,
    VERSIONS,
    VIEWER_FAB,
    VIEWER_FIN,
    VIEWER_OPS,
    RegistrationWorld,
    audit_text,
    bearer_for,
    install,
    run,
    seed_principal,  # pyright: ignore[reportPrivateUsage]
)
from .world import build_world

BOTH_OID = "a1b2c3d4-0000-4000-8000-00000000f077"


@pytest.fixture(scope="module")
def rworld() -> RegistrationWorld:
    """One shared world: every case here only reads (and appends audit records)."""
    installed = install(build_world())
    seed_principal(
        installed.world["contoso"],
        BOTH_OID,
        roles=(
            PolicyRoleAssignment(
                assignment_id="ra-both", role=Role.VIEWER, domain_ids=(FIN_ID, OPS_ID)
            ),
        ),
        memberships=(FIN_ID, OPS_ID),
    )
    return installed


def get(rworld: RegistrationWorld, headers: dict[str, str], path: str, **params: Any) -> Any:
    dep = rworld.world["contoso"]
    return dep.client.get(path, headers=headers, params=params or None)


def revision_ids(rworld: RegistrationWorld, entity_id: str) -> list[str]:
    from neurosphere_core.catalog.revisions.record import plain

    from .test_agent_match import writer_scope

    page = run(rworld.revisions.list(writer_scope(), entity_id, limit=100))
    return [str(plain(r.revision_id)) for r in page.items]


def test_history_of_an_unreadable_entity_is_the_answer_for_a_missing_one(
    rworld: RegistrationWorld,
) -> None:
    dep = rworld.world["contoso"]
    headers = dep.bearer(VIEWER_OPS)
    hidden = get(rworld, headers, VERSIONS, entity_id=FIN_AGENT)
    missing = get(rworld, headers, VERSIONS, entity_id=MISSING_AGENT)
    assert hidden.status_code == missing.status_code == 404
    assert hidden.headers.get("content-type") == missing.headers.get("content-type")
    assert _strip(hidden.json(), FIN_AGENT) == _strip(missing.json(), MISSING_AGENT)
    for fragment in (*FIN_FRAGMENTS, *revision_ids(rworld, FIN_AGENT)):
        assert fragment not in hidden.text, fragment


def test_diff_of_an_unreadable_entity_is_the_answer_for_a_missing_one(
    rworld: RegistrationWorld,
) -> None:
    dep = rworld.world["contoso"]
    headers = dep.bearer(VIEWER_OPS)
    path = f"{VERSIONS}/diff"
    hidden = get(rworld, headers, path, entity_id=FIN_AGENT, **{"from": 1, "to": 2})
    missing = get(rworld, headers, path, entity_id=MISSING_AGENT, **{"from": 1, "to": 2})
    assert hidden.status_code == missing.status_code == 404
    assert _strip(hidden.json(), FIN_AGENT) == _strip(missing.json(), MISSING_AGENT)
    assert "new.cap" not in hidden.text
    for fragment in (*FIN_FRAGMENTS, *revision_ids(rworld, FIN_AGENT)):
        assert fragment not in hidden.text, fragment


def _strip(payload: dict[str, Any], entity_id: str) -> str:
    """The body with the caller's own query value removed, so only differences remain."""
    body = {k: v for k, v in payload.items() if k != "correlation_id"}
    return json.dumps(body, sort_keys=True).replace(entity_id, "<id>")


def test_other_customer_gets_the_same_404_for_revisions(rworld: RegistrationWorld) -> None:
    fab = rworld.world["fabrikam"]
    hidden = fab.client.get(
        VERSIONS, headers=fab.bearer(VIEWER_FAB), params={"entity_id": FIN_AGENT}
    )
    missing = fab.client.get(
        VERSIONS, headers=fab.bearer(VIEWER_FAB), params={"entity_id": MISSING_AGENT}
    )
    assert hidden.status_code == missing.status_code == 404
    assert _strip(hidden.json(), FIN_AGENT) == _strip(missing.json(), MISSING_AGENT)
    assert "contoso" not in hidden.text.replace(FIN_AGENT, "")


def test_entitled_callers_do_see_the_history(rworld: RegistrationWorld) -> None:
    """The control: finance viewer sees finance revisions, a two-domain viewer sees both."""
    dep = rworld.world["contoso"]
    fin = get(rworld, dep.bearer(VIEWER_FIN), VERSIONS, entity_id=FIN_AGENT)
    assert fin.status_code == 200, fin.text
    assert [i["revision"]["entity_version"] for i in fin.json()["items"]] == [2, 1]
    both = bearer_for(dep, BOTH_OID)
    for entity in (FIN_AGENT, OPS_AGENT):
        seen = get(rworld, both, VERSIONS, entity_id=entity)
        assert seen.status_code == 200, seen.text
        assert len(seen.json()["items"]) == 2


def test_revision_store_filters_by_scope(rworld: RegistrationWorld) -> None:
    """Below the route: the store itself returns nothing outside the caller's scope."""
    dep = rworld.world["contoso"]
    scope = dep.scope(VIEWER_OPS)
    page = run(rworld.revisions.list(scope, FIN_AGENT, limit=100))
    assert len(page.items) == 0
    assert run(rworld.revisions.get(scope, FIN_AGENT, 1)) is None
    assert len(run(rworld.revisions.list(scope, OPS_AGENT, limit=100)).items) == 2


def test_allowed_history_read_audits_domain_and_count_but_no_ids(
    rworld: RegistrationWorld,
) -> None:
    dep = rworld.world["contoso"]
    ids = revision_ids(rworld, FIN_AGENT)
    assert ids
    response = get(rworld, dep.bearer(VIEWER_FIN), VERSIONS, entity_id=FIN_AGENT)
    assert response.status_code == 200
    text = audit_text(dep)
    assert "catalog.versions" in text
    for fragment in (FIN_AGENT, OPS_AGENT, *ids):
        assert fragment not in text, f"{fragment} reached the audit chain"


def test_undeclared_list_never_counts_or_names_the_other_domain(
    rworld: RegistrationWorld,
) -> None:
    dep = rworld.world["contoso"]
    response = get(rworld, dep.bearer(VIEWER_OPS), UNDECLARED)
    assert response.status_code == 200
    payload = response.json()
    assert [i["entity_id"] for i in payload["items"]] == [OPS_DRAFT]
    assert payload["total"] == 1 and payload["scanned"] == 1
    for fragment in FIN_FRAGMENTS:
        assert fragment not in response.text, fragment
    entitled = get(rworld, bearer_for(dep, BOTH_OID), UNDECLARED).json()
    assert {i["entity_id"] for i in entitled["items"]} == {FIN_DRAFT, OPS_DRAFT}


def test_undeclared_for_another_customer_is_empty_not_forbidden(
    rworld: RegistrationWorld,
) -> None:
    fab = rworld.world["fabrikam"]
    payload = fab.client.get(UNDECLARED, headers=fab.bearer(VIEWER_FAB)).json()
    assert payload["items"] == [] and payload["total"] == 0 and payload["scanned"] == 0


def test_completeness_counts_only_the_callers_domains(rworld: RegistrationWorld) -> None:
    dep = rworld.world["contoso"]
    ops = get(rworld, dep.bearer(VIEWER_OPS), COMPLETENESS).json()
    both = get(rworld, bearer_for(dep, BOTH_OID), COMPLETENESS).json()
    assert ops["total"] == 1 and both["total"] == 2
    for fragment in FIN_FRAGMENTS:
        assert fragment not in json.dumps(ops), fragment


def test_allowed_undeclared_and_completeness_reads_audit_no_ids(
    rworld: RegistrationWorld,
) -> None:
    dep = rworld.world["contoso"]
    headers = dep.bearer(VIEWER_FIN)
    assert get(rworld, headers, UNDECLARED).status_code == 200
    assert get(rworld, headers, COMPLETENESS).status_code == 200
    text = audit_text(dep)
    assert "catalog.undeclared" in text and "catalog.completeness" in text
    for fragment in (FIN_AGENT, FIN_DRAFT, OPS_AGENT, OPS_DRAFT):
        assert fragment not in text, f"{fragment} reached the audit chain"


def test_no_foreign_id_reaches_the_logs(
    rworld: RegistrationWorld, caplog: pytest.LogCaptureFixture
) -> None:
    dep = rworld.world["contoso"]
    headers = dep.bearer(VIEWER_OPS)
    with caplog.at_level(logging.DEBUG):
        get(rworld, headers, VERSIONS, entity_id=FIN_AGENT)
        get(rworld, headers, UNDECLARED)
        get(rworld, headers, COMPLETENESS)
    logged = "\n".join(record.getMessage() for record in caplog.records)
    for fragment in (FIN_DRAFT, FIN_ID, *revision_ids(rworld, FIN_AGENT)):
        assert fragment not in logged, fragment
