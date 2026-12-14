"""The entity_type query filter must accept every entity type (PRP-110 clarification 17)."""

from __future__ import annotations

from typing import get_args

from neurosphere_api.catalog import router as catalog_router
from neurosphere_api.ui_adapters import catalog as ui_catalog
from neurosphere_contracts.catalog.v1.common import EntityType
from pydantic import TypeAdapter


def _all_types() -> list[str]:
    root = EntityType.model_fields["root"].annotation
    return list(get_args(root))


def test_every_entity_type_fits_both_filters() -> None:
    names = _all_types()
    assert len(names) == 15
    for module in (catalog_router, ui_catalog):
        TypeAdapter(module.EntityTypes).validate_python(names)
