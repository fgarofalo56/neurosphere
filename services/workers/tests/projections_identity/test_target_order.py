"""Target order (PRP-118 review): least recently tried first, so identities that can never be
collected cannot hold the per-run cap and starve the rest."""

from __future__ import annotations

from typing import Any, cast

from neurosphere_core.catalog.repo.documents import parse_entity
from neurosphere_workers.projections.identity import projection
from neurosphere_workers.projections.identity.projection import IdentityProjection

from .identity_world import _example  # pyright: ignore[reportPrivateUsage]


def _identity(n: int, **attributes: str) -> Any:
    doc = _example("workload_identity.managed-identity-user.json")
    doc.update(
        id=f"{doc['id']}-{n}",
        client_id=f"00000000-0000-4000-8000-0000000000{n:02d}",
        resource_id=None,
        attributes=attributes or None,
    )
    return parse_entity(doc)


class _Catalog:
    def __init__(self, entities: list[Any]) -> None:
        self.entities = entities

    async def list_entities(self, *, entity_type: str, limit: int) -> list[Any]:
        return self.entities[:limit] if entity_type == "workload_identity" else []


class _Env:
    def __init__(self, entities: list[Any]) -> None:
        self.catalog = _Catalog(entities)


async def test_never_collectable_identities_move_behind_untried_ones(monkeypatch: Any) -> None:
    stuck = [
        _identity(n, entitlement_checked_at="2026-12-18T08:00:00Z", entitlement_reason="x")
        for n in range(1, 4)
    ]
    fresh = _identity(10)
    collected = _identity(
        11,
        entitlement_checked_at="2026-12-17T08:00:00Z",
        entitlement_collected_at="2026-12-17T08:00:00Z",
    )
    monkeypatch.setattr(projection, "MAX_TARGETS_PER_RUN", 2)
    found = await IdentityProjection(cast(Any, _Env([*stuck, collected, fresh]))).targets()
    assert [t.identity_id for t in found] == [fresh.id, collected.id]
