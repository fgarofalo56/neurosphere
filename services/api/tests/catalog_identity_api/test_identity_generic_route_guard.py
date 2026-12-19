"""PRP-118: the generic catalog routes cannot create, import or edit a workload identity, so the
run-as route's checks (declared discovery, deterministic id, audit) cannot be skipped."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from authz.authz_helpers import FINANCE  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    STEWARD_FINANCE,
    agent_id,
)
from identity_api_support import (  # pyright: ignore[reportMissingImports]
    CLIENT,
    body,
    run_as,
    seeded,
)
from neurosphere_core.catalog.identity import workload_identity_id

_EXAMPLE = (
    Path(__file__).resolve().parents[4]
    / "packages/contracts/schemas/catalog/v1/examples/valid"
    / "workload_identity.managed-identity-user.json"
)
IDENTITY_ID = workload_identity_id("commercial", "contoso", client_id=CLIENT)


def _doc(**over: Any) -> dict[str, Any]:
    raw = json.loads(_EXAMPLE.read_text(encoding="utf-8"))
    raw.update(id=IDENTITY_ID, domain_id=FINANCE, client_id=CLIENT, resource_id=None)
    raw.update(over)
    return raw


def test_generic_create_is_refused() -> None:
    api = seeded()
    response = api.post(STEWARD_FINANCE, "/entities", _doc())
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "identity_route_required"
    assert api.stored(IDENTITY_ID) is None


def test_generic_import_is_refused_per_item() -> None:
    api = seeded()
    response = api.post(STEWARD_FINANCE, "/import", {"items": [_doc()], "dry_run": False})
    assert response.status_code == 422, response.text
    out = response.json()
    assert out["committed"] is False
    assert out["items"][0]["code"] == "identity_route_required"
    assert api.stored(IDENTITY_ID) is None


def test_generic_update_cannot_swap_client_or_forge_discovery() -> None:
    api = seeded()
    declared = run_as(api, STEWARD_FINANCE, body())
    assert declared.status_code == 201, declared.text
    stored = declared.json()["identity"]
    forged = dict(
        stored, discovery="discovered", attributes={"entitlement_collection": "collected"}
    )
    forged["client_id"] = "00000000-0000-4000-8000-0000000000b2"
    response = api.put(STEWARD_FINANCE, f"/entities/{IDENTITY_ID}", forged, stored["etag"])
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "identity_route_required"
    after = api.stored(IDENTITY_ID)
    assert after is not None and after.client_id is not None
    assert str(after.discovery) == "declared"
    assert agent_id("bot")
