"""Builders for the label model tests (synthetic ids only)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from catalog_access.access_helpers import NS, asset  # pyright: ignore[reportMissingImports]
from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource
from neurosphere_contracts.catalog.v1.label_mapping import LabelMapping
from neurosphere_core.catalog.labels import SystemConnection

__all__ = ["NS", "OBSERVED", "domain_id", "labelled", "mapping"]

OBSERVED = "2026-12-01T08:00:00Z"


def domain_id(name: str = "a") -> str:
    return f"commercial:{NS}:neurosphere:domain:{name}"


def labelled(
    name: str,
    labels: Sequence[tuple[str, str, str]] = (),
    domain: str = "a",
    **patch: Any,
) -> GroundingSource:
    """A grounding source with ``(system, kind, id)`` customer labels and no declared value."""
    base: dict[str, Any] = {
        "sensitivity_categories": [],
        "classification": "unknown",
        "contains_personal_data": None,
        "external_labels": [
            {
                "system": system,
                "label_kind": kind,
                "label_id": label_id,
                "label_name": f"name of {label_id}",
                "observed_at": OBSERVED,
            }
            for system, kind, label_id in labels
        ],
    }
    base.update(patch)
    return asset(name, domain, **base)


def mapping(
    entries: Sequence[tuple[str, str, Sequence[str], str | None]],
    *,
    system: str = "purview",
    domain: str = "a",
    mapping_id: str = "m1",
    version: int = 1,
) -> LabelMapping:
    return LabelMapping.model_validate(
        {
            "schema_version": "1.0.0",
            "mapping_id": mapping_id,
            "cloud": "commercial",
            "customer_id": NS,
            "domain_id": domain_id(domain),
            "system": system,
            "entries": [
                {
                    "label_kind": kind,
                    "label_id": label_id,
                    "sensitivity_categories": list(cats),
                    "classification": cls,
                }
                for kind, label_id, cats, cls in entries
            ],
            "version": version,
        }
    )


def connection(system: str = "purview", **patch: Any) -> SystemConnection:
    from datetime import UTC, datetime

    values: dict[str, Any] = {
        "system": system,
        "configured": True,
        "run_state": "healthy",
        "last_success": datetime(2026, 12, 1, tzinfo=UTC),
    }
    values.update(patch)
    return SystemConnection(**values)
