"""PRP-118 AC7: no token, Authorization header, vendor display name or response body reaches a
log line, the connector status document, an audit record or a stored catalog document."""

from __future__ import annotations

import logging

import pytest
from connector_runner_role.connector_runner_support import (  # pyright: ignore[reportMissingImports]
    audit_text,
)
from neurosphere_core.catalog import EntityFilter
from neurosphere_core.paging import PageRequest
from projections_identity.identity_world import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FAKE_TOKEN,
    SCOPE,
    IdentityWorld,
)

FORBIDDEN = (FAKE_TOKEN, "Bearer ", "SYNTHETIC-NAME", "SYNTHETIC-BODY")
ALL_ON = {"arm_scopes": SCOPE, "include_directory_roles": True, "include_delegated_grants": True}


async def _everything(world: IdentityWorld, identity_id: str) -> str:
    parts: list[str] = []
    status = await world.statuses.get(CUSTOMER, "entra-a")
    if status is not None:
        parts.append(status.model_dump_json())
    audit = audit_text(world)
    assert audit, "the run wrote no audit record"
    parts.append(audit)
    entity = await world.identity(identity_id)
    parts.append(entity.model_dump_json())
    for edge in await world.entitlement_edges(identity_id):
        parts.append(edge.model_dump_json())
    scope = await world.scopes.get()
    page = await world.catalog.list_entities(scope, EntityFilter(), PageRequest(page_size=200))
    parts.extend(e.model_dump_json() for e in page.items)
    return "\n".join(parts)


@pytest.mark.parametrize(
    "status",
    [{}, {"appRoleAssignments": 403}, {"Microsoft.Authorization": 500}, {"servicePrincipals": 401}],
    ids=["ok", "graph-403", "arm-500", "lookup-401"],
)
async def test_nothing_secret_or_vendor_text_is_stored_or_logged(
    status: dict[str, int], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    world = IdentityWorld()
    ids = await world.seed()
    world.tenant.status = status
    await world.run(world.config(settings=ALL_ON))
    assert world.tenant.requests, "the connector made no vendor call"
    text = await _everything(world, ids["identity"]) + caplog.text
    for needle in FORBIDDEN:
        assert needle not in text, needle
    # The token was sent, and only in the Authorization header of a vendor request.
    assert all(
        r.headers.get("Authorization") == f"Bearer {FAKE_TOKEN}" for r in world.tenant.requests
    )


async def test_a_credential_failure_message_never_reaches_the_status(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    world = IdentityWorld()
    ids = await world.seed()
    world.credential_ok = False  # the fake factory raises with the token text in its message
    await world.run()
    text = await _everything(world, ids["identity"]) + caplog.text
    assert FAKE_TOKEN not in text
