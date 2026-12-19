"""Mappings are admin_config documents; the resolver fails safe."""

from __future__ import annotations

import pytest
from catalog_access.access_helpers import NS  # pyright: ignore[reportMissingImports]
from neurosphere_core.admin import InMemoryAdminConfigRepository, validate_admin_body
from neurosphere_core.catalog.labels import LabelMappingStore, LabelResolver
from neurosphere_core.errors import InvalidSchemaError

from .labels_support import domain_id, labelled, mapping

ACTOR = f"commercial:{NS}:entra:person:p-" + "0c" * 32
BODY = mapping([("classification", "x", ["pii"], "internal")])


def _repo() -> InMemoryAdminConfigRepository:
    return InMemoryAdminConfigRepository(cloud="commercial")


async def test_kind_is_registered_and_round_trips() -> None:
    repo = _repo()
    await repo.create(NS, "label_mapping", "m1", BODY, updated_by=ACTOR)
    store = LabelMappingStore(repo)
    docs = await store.documents(NS)
    assert [d.body.mapping_id for d in docs] == ["m1"]  # type: ignore[union-attr]
    assert await store.documents(NS, {domain_id("b")}) == []
    assert (await store.get(NS, "m1")) is not None
    assert (await store.get(NS, "nope")) is None


def test_unknown_category_and_duplicate_labels_are_invalid() -> None:
    raw = BODY.model_dump(mode="json")
    raw["entries"][0]["sensitivity_categories"] = ["nope"]
    with pytest.raises(InvalidSchemaError):
        validate_admin_body("label_mapping", raw, customer_id=NS)
    dup = BODY.model_dump(mode="json")
    dup["entries"].append(dict(dup["entries"][0]))
    with pytest.raises(InvalidSchemaError):
        validate_admin_body("label_mapping", dup, customer_id=NS)


def test_another_customer_is_refused() -> None:
    with pytest.raises(InvalidSchemaError):
        validate_admin_body("label_mapping", BODY, customer_id="other")


async def test_resolver_fails_safe_when_mappings_cannot_be_read() -> None:
    class Broken:
        async def mappings(self, scope: object) -> list[object]:
            raise RuntimeError("store down")

    prepared = await LabelResolver(Broken()).prepare(None)  # type: ignore[arg-type]
    assert prepared.degraded is True
    value = await prepared.effective(labelled("a", [("purview", "classification", "x")]))
    assert value.categories is None  # nothing invented, nothing lowered
