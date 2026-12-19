"""Harness for the PRP-120 label route tests: the catalog API harness with the label router
mounted at its real prefix, an in-memory admin configuration store and seeded grounding sources
(synthetic ids only)."""

from __future__ import annotations

from typing import Any

from authz.authz_helpers import FINANCE, OPERATIONS  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    NS,
    PREFIX,
    Api,
    example,
    make_api,
)
from neurosphere_api.catalog import build_router
from neurosphere_api.catalog.labels import build_router as build_labels_router
from neurosphere_api.catalog.labels.service import STATE_ATTRIBUTE
from neurosphere_core.admin.store import InMemoryAdminConfigRepository

__all__ = [
    "LABELS",
    "entry",
    "get_mappings",
    "grounding",
    "put_mapping",
    "seeded",
    "status",
    "unmapped",
]

LABELS = "/api/v1/catalog/labels"


def grounding(name: str, domain: str = FINANCE, **patch: Any) -> dict[str, Any]:
    raw = example("grounding_source.minimal-and-typical.json")
    raw.update(id=f"{NS}:foundry:grounding_source:{name}", domain_id=domain, display_name=name)
    raw.update(patch)
    return raw


def label(kind: str = "tag", label_id: str = "gold", system: str = "purview") -> dict[str, Any]:
    return {
        "system": system,
        "label_kind": kind,
        "label_id": label_id,
        "label_name": label_id,
        "source_asset_ref": None,
        "observed_at": "2026-12-01T08:00:00Z",
    }


def seeded(*, with_store: bool = True) -> Api:
    api = make_api(routers={PREFIX: build_router(), LABELS: build_labels_router()})
    if with_store:
        setattr(api.h.app.state, STATE_ATTRIBUTE, InMemoryAdminConfigRepository(cloud="commercial"))
    api.seed(
        grounding("ledger", external_labels=[label("tag", "gold"), label("classification", "FIN")]),
        grounding("plain"),
        grounding("ops-ledger", OPERATIONS, external_labels=[label("tag", "ops-only")]),
    )
    return api


def entry(
    label_id: str = "gold", categories: list[str] | None = None, kind: str = "tag", **over: Any
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "label_kind": kind,
        "label_id": label_id,
        "sensitivity_categories": categories or ["financial"],
    }
    out.update(over)
    return out


def put_mapping(
    api: Api,
    who: str | None,
    mapping_id: str = "fin-map",
    entries: list[dict[str, Any]] | None = None,
    *,
    domain: str = FINANCE,
    etag: str | None = None,
    prefix: str = LABELS,
    **body: Any,
) -> Any:
    headers = api.h.auth(who) if who else {}
    if etag is not None:
        headers = {**headers, "If-Match": etag}
    payload = {"system": "purview", "entries": entries if entries is not None else [entry()]}
    payload.update(body)
    return api.h.client.put(
        f"{prefix}/domains/{domain}/mappings/{mapping_id}", json=payload, headers=headers
    )


def get_mappings(api: Api, who: str | None, domain: str = FINANCE, prefix: str = LABELS) -> Any:
    headers = api.h.auth(who) if who else {}
    return api.h.client.get(f"{prefix}/domains/{domain}/mappings", headers=headers)


def unmapped(api: Api, who: str | None, domain: str = FINANCE, prefix: str = LABELS) -> Any:
    headers = api.h.auth(who) if who else {}
    return api.h.client.get(f"{prefix}/domains/{domain}/unmapped", headers=headers)


def status(api: Api, who: str | None, domain: str = FINANCE, prefix: str = LABELS) -> Any:
    headers = api.h.auth(who) if who else {}
    return api.h.client.get(f"{prefix}/domains/{domain}/status", headers=headers)
