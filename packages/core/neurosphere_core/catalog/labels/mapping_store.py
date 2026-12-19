"""Label mappings over the admin configuration store (PRP-120 clarification 5).

Mappings are ``admin_config`` documents of kind ``label_mapping``. This module only reads and
parses them; the audited, ``If-Match`` guarded write is the API's. The store takes the customer id
from the server-derived scope, never from a request.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Sequence
from typing import Final

from neurosphere_contracts.admin.v1.admin_config_document import AdminConfigDocument
from neurosphere_contracts.catalog.v1.label_mapping import LabelMapping

from neurosphere_core.admin.store import AdminConfigRepository
from neurosphere_core.catalog.labels.ports import (
    InferredSensitivityReader,
    LabelConnectionSource,
    LabelMappingSource,
    NoInference,
    SystemConnection,
)
from neurosphere_core.catalog.labels.precedence import EffectiveSensitivity, effective_sensitivity
from neurosphere_core.scope import IdentityScope

__all__ = [
    "LABEL_MAPPING_KIND",
    "LabelMappingStore",
    "LabelResolver",
    "PreparedLabels",
]

LABEL_MAPPING_KIND: Final = "label_mapping"
MAX_MAPPINGS: Final = 200
_log = logging.getLogger("neurosphere_core.catalog.labels")


class LabelMappingStore:
    def __init__(self, repository: AdminConfigRepository) -> None:
        self._repo = repository

    async def documents(
        self, customer_id: str, domains: Collection[str] | None = None
    ) -> list[AdminConfigDocument]:
        """Active mapping documents of the customer, in ``domains`` when given."""
        docs = await self._repo.list_by_kind(customer_id, LABEL_MAPPING_KIND, limit=MAX_MAPPINGS)
        out: list[AdminConfigDocument] = []
        for doc in docs:
            body = doc.body
            if not isinstance(body, LabelMapping):
                continue
            if domains is not None and body.domain_id.root not in domains:
                continue
            out.append(doc)
        return out

    async def get(self, customer_id: str, mapping_id: str) -> AdminConfigDocument | None:
        doc = await self._repo.get(customer_id, LABEL_MAPPING_KIND, mapping_id)
        return doc if doc is not None and isinstance(doc.body, LabelMapping) else None

    async def mappings(self, scope: IdentityScope) -> Sequence[LabelMapping]:
        """``LabelMappingSource``: the scope's allowed domains only."""
        docs = await self.documents(str(scope.customer_id), frozenset(scope.allowed_domains))
        return [d.body for d in docs if isinstance(d.body, LabelMapping)]


class PreparedLabels:
    """Mappings and connection state loaded once for one question or request."""

    def __init__(
        self,
        mappings: Sequence[LabelMapping],
        connections: Sequence[SystemConnection],
        inferred: InferredSensitivityReader,
        *,
        degraded: bool = False,
    ) -> None:
        self.mappings = tuple(mappings)
        self.connections = tuple(connections)
        self.degraded = degraded
        self._inferred = inferred

    async def effective(self, asset: object) -> EffectiveSensitivity:
        from neurosphere_contracts.catalog.v1.grounding_source import GroundingSource

        assert isinstance(asset, GroundingSource)
        return effective_sensitivity(asset, self.mappings, await self._inferred.inferred(asset))


class LabelResolver:
    """What the access engine holds: where mappings, connection state and inference come from."""

    def __init__(
        self,
        mappings: LabelMappingSource,
        connections: LabelConnectionSource | None = None,
        inferred: InferredSensitivityReader | None = None,
    ) -> None:
        self._mappings = mappings
        self._connections = connections
        self._inferred = inferred or NoInference()

    async def prepare(self, scope: IdentityScope) -> PreparedLabels:
        degraded = False
        try:
            mappings = await self._mappings.mappings(scope)
        except Exception:  # a failed read must never lower the answer: fall back to no labels
            _log.warning("label mappings unavailable", extra={"event": "labels.mappings_failed"})
            mappings, degraded = (), True
        connections: Sequence[SystemConnection] = ()
        if self._connections is not None:
            try:
                connections = await self._connections.connections(scope)
            except Exception:
                _log.warning(
                    "label connection state unavailable",
                    extra={"event": "labels.connections_failed"},
                )
                degraded = True
        return PreparedLabels(mappings, connections, self._inferred, degraded=degraded)
