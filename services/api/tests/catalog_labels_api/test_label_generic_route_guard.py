"""PRP-120: the generic catalog routes cannot write connector labels, so a steward cannot forge a
customer label (and with it a precedence input) by editing a grounding source."""

from __future__ import annotations

from typing import Any

from catalog_api_helpers import STEWARD_FINANCE  # pyright: ignore[reportMissingImports]
from labels_api_support import (  # pyright: ignore[reportMissingImports]
    grounding,
    label,
    seeded,
)

LEDGER = "commercial:contoso:foundry:grounding_source:ledger"


def _fresh(name: str, **over: Any) -> dict[str, Any]:
    doc = grounding(name, **over)
    doc.pop("etag", None)
    return doc


def _stored_labels(api: Any, entity_id: str = LEDGER) -> list[tuple[str, str]]:
    stored = api.stored(entity_id)
    assert stored is not None
    return sorted((str(lb.system), lb.label_id) for lb in (stored.external_labels or []))


def test_create_with_a_purview_label_is_refused() -> None:
    api = seeded()
    doc = _fresh("forged", external_labels=[label("tag", "gold")])
    response = api.post(STEWARD_FINANCE, "/entities", doc)
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "connector_labels_not_writable"


def test_create_with_a_manual_label_is_allowed() -> None:
    api = seeded()
    doc = _fresh("manual", external_labels=[label("tag", "mine", system="manual")])
    response = api.post(STEWARD_FINANCE, "/entities", doc)
    assert response.status_code == 201, response.text


def test_import_refuses_the_item() -> None:
    api = seeded()
    doc = _fresh("forged", external_labels=[label("tag", "gold")])
    response = api.post(STEWARD_FINANCE, "/import", {"items": [doc], "dry_run": False})
    assert response.status_code == 422, response.text
    assert response.json()["items"][0]["code"] == "connector_labels_not_writable"


def _doc_of(api: Any) -> tuple[dict[str, Any], str]:
    current = api.get(STEWARD_FINANCE, f"/entities/{LEDGER}")
    assert current.status_code == 200, current.text
    return current.json(), current.headers["ETag"]


def test_update_cannot_add_change_or_drop_a_connector_label() -> None:
    api = seeded()
    before = _stored_labels(api)
    doc, etag = _doc_of(api)
    added = dict(doc, external_labels=[*doc["external_labels"], label("tag", "extra")])
    response = api.put(STEWARD_FINANCE, f"/entities/{LEDGER}", added, etag)
    assert response.status_code == 403, response.text
    assert response.json()["reason"] == "connector_labels_not_writable"
    dropped = dict(doc, external_labels=[])
    assert api.put(STEWARD_FINANCE, f"/entities/{LEDGER}", dropped, etag).status_code == 403
    renamed = dict(
        doc, external_labels=[dict(lb, label_id="other") for lb in doc["external_labels"]]
    )
    assert api.put(STEWARD_FINANCE, f"/entities/{LEDGER}", renamed, etag).status_code == 403
    assert _stored_labels(api) == before


def test_update_that_round_trips_keeps_connector_labels_and_adds_manual_ones() -> None:
    api = seeded()
    doc, etag = _doc_of(api)
    manual = label("tag", "mine", system="manual")
    changed = dict(doc, display_name="renamed", external_labels=[*doc["external_labels"], manual])
    response = api.put(STEWARD_FINANCE, f"/entities/{LEDGER}", changed, etag)
    assert response.status_code == 200, response.text
    assert _stored_labels(api) == [
        ("manual", "mine"),
        ("purview", "FIN"),
        ("purview", "gold"),
    ]


def test_update_that_omits_the_field_keeps_the_stored_labels() -> None:
    api = seeded()
    doc, etag = _doc_of(api)
    doc.pop("external_labels")
    response = api.put(STEWARD_FINANCE, f"/entities/{LEDGER}", dict(doc, display_name="x"), etag)
    assert response.status_code == 200, response.text
    assert _stored_labels(api) == [("purview", "FIN"), ("purview", "gold")]
