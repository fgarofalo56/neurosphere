"""PRP-120 AC5: steward-only, audited, If-Match guarded label mappings and the unmapped list."""

from __future__ import annotations

import asyncio

from authz.authz_helpers import OPERATIONS  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    STEWARD_BOTH,
    STEWARD_FINANCE,
    VIEWER,
)
from labels_api_support import (  # pyright: ignore[reportMissingImports]
    entry,
    get_mappings,
    put_mapping,
    seeded,
    unmapped,
)

CHAIN = "contoso.admin-config"


def test_a_steward_creates_then_replaces_with_if_match_and_it_is_audited() -> None:
    api = seeded()
    created = put_mapping(api, STEWARD_FINANCE)
    assert created.status_code == 201, created.text
    first = created.json()
    assert first["version"] == 1 and first["domain_id"].endswith(":finance")
    etag = created.headers["ETag"]
    replaced = put_mapping(
        api, STEWARD_FINANCE, entries=[entry("gold", ["financial", "pii"])], etag=etag
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["version"] == 2
    assert replaced.json()["entries"][0]["sensitivity_categories"] == ["financial", "pii"]
    records = asyncio.run(api.audit_records(CHAIN))
    ops = [(r.operation, r.kind) for r in records]
    assert ops.count(("catalog.label_mapping_replace", "after")) == 2
    assert ("catalog.label_mapping_replace", "before") in ops


def test_a_replace_without_if_match_or_with_a_stale_one_is_refused() -> None:
    api = seeded()
    etag = put_mapping(api, STEWARD_FINANCE).headers["ETag"]
    missing = put_mapping(api, STEWARD_FINANCE)
    assert missing.status_code == 422
    assert missing.json()["reason"] == "precondition_required"
    assert put_mapping(api, STEWARD_FINANCE, etag=etag).status_code == 200
    stale = put_mapping(api, STEWARD_FINANCE, etag=etag)
    assert stale.status_code == 409
    assert stale.json()["reason"] == "admin_config_modified"
    version = get_mappings(api, STEWARD_FINANCE).json()["items"][0]["version"]
    assert version == 2


def test_an_unknown_category_is_422_and_stores_nothing() -> None:
    api = seeded()
    bad = put_mapping(api, STEWARD_FINANCE, entries=[entry("gold", ["top-secret"])])
    assert bad.status_code == 422
    assert get_mappings(api, STEWARD_FINANCE).json()["items"] == []


def test_a_duplicate_label_in_one_mapping_is_422() -> None:
    api = seeded()
    both = put_mapping(api, STEWARD_FINANCE, entries=[entry("gold"), entry("gold", ["pii"])])
    assert both.status_code == 422, both.text


def test_body_scope_keys_are_ignored() -> None:
    api = seeded()
    ok = put_mapping(
        api,
        STEWARD_FINANCE,
        customer_id="fabrikam",
        cloud="government",
        domain_id="commercial:contoso:neurosphere:domain:operations",
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["domain_id"].endswith(":finance")


def test_a_viewer_cannot_write_and_a_steward_of_another_domain_cannot_either() -> None:
    api = seeded()
    assert put_mapping(api, VIEWER).status_code == 403
    other = put_mapping(api, STEWARD_FINANCE, domain=OPERATIONS)
    assert other.status_code == 403
    assert get_mappings(api, STEWARD_BOTH).json()["items"] == []
    assert get_mappings(api, STEWARD_BOTH, domain=OPERATIONS).json()["items"] == []


def test_a_mapping_id_of_another_domain_is_not_found_and_not_replaced() -> None:
    api = seeded()
    etag = put_mapping(api, STEWARD_BOTH, "shared").headers["ETag"]
    moved = put_mapping(api, STEWARD_BOTH, "shared", domain=OPERATIONS, etag=etag)
    assert moved.status_code == 404
    assert moved.json()["reason"] == "mapping_not_found"


def test_reads_are_domain_scoped() -> None:
    api = seeded()
    put_mapping(api, STEWARD_FINANCE)
    assert len(get_mappings(api, VIEWER).json()["items"]) == 1
    assert get_mappings(api, VIEWER, domain=OPERATIONS).status_code in (403, 404)


def test_unmapped_lists_only_labels_no_mapping_covers_in_the_domain() -> None:
    api = seeded()
    before = unmapped(api, VIEWER).json()
    keys = {(i["system"], i["label_kind"], i["label_id"]) for i in before["items"]}
    assert keys == {("purview", "tag", "gold"), ("purview", "classification", "FIN")}
    assert all(i["assets"] == 1 for i in before["items"])
    put_mapping(api, STEWARD_FINANCE)
    after = unmapped(api, VIEWER).json()
    assert {(i["label_kind"], i["label_id"]) for i in after["items"]} == {("classification", "FIN")}
    assert after["truncated"] is False
    # The operations asset's label is never shown for the finance domain.
    assert "ops-only" not in str(after)


def test_a_mapping_does_not_leak_through_the_alias_either() -> None:
    api = seeded()
    put_mapping(api, STEWARD_FINANCE)
    alias = get_mappings(api, VIEWER, prefix="/api/v1/catalog/labels")
    assert alias.status_code == 200
