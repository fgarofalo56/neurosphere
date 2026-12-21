"""The owner stamp (PRP-130 clarification 7): an attested ``still_owned`` statement on an owner
record sets that owner's ``recertified_at`` and ``recertify_by``, so the PRP-56
``catalog_ownership`` source reports it with no new source.

The worker writes through the catalog repository in its OWN derived scope. The repository checks
cloud, customer and domain, not ``catalog.curate`` (the curate check lives in the API service),
so the guard here is the evidence: only an obligation that is ``attested`` with ``still_owned``,
only the owner it names, only while that owner is active, only in the obligation's domain, and
only when the owner's ``recertified_at`` is older than the attestation (a rerun, or a newer
manual recertification, changes nothing). A stale ETag raises and the next tick retries.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Final

from neurosphere_core.catalog.attestation import Obligation
from neurosphere_core.catalog.attestation.models import format_ts, parse_ts
from neurosphere_core.catalog.protocol import CatalogRepository
from neurosphere_core.catalog.repo.documents import parse_entity
from neurosphere_core.scope import IdentityScope

__all__ = ["CatalogOwnerStamper"]

_OWNER: Final = "owner"


def _text(value: object) -> str | None:
    while hasattr(value, "root"):
        value = getattr(value, "root")  # noqa: B009
    return value if isinstance(value, str) else None


class CatalogOwnerStamper:
    def __init__(self, catalog: CatalogRepository) -> None:
        self._catalog = catalog

    async def stamp(
        self, scope: IdentityScope, obligation: Obligation, valid_for_days: int, now: datetime
    ) -> str:
        record = obligation.attestation
        if (
            record.status != "attested"
            or record.statement_code != "still_owned"
            or record.attestation_kind != "owner_recertification"
            or record.attested_at is None
        ):
            return "skipped"
        owner = await self._catalog.get_entity(scope, record.subject_id)
        if (
            owner is None
            or owner.entity_type != _OWNER
            or _text(getattr(owner, "domain_id", None)) != obligation.domain_id
            or _text(owner.lifecycle_status) != "active"
        ):
            return "skipped"
        attested = parse_ts(record.attested_at.root)
        body = owner.model_dump(mode="json")
        current = body.get("recertified_at")
        if isinstance(current, str) and parse_ts(current) >= attested:
            return "current"
        body.update(
            recertified_at=format_ts(attested),
            recertify_by=format_ts(attested + timedelta(days=valid_for_days)),
            updated_at=format_ts(now),
        )
        await self._catalog.update_entity(scope, parse_entity(body), owner.etag.root)
        return "stamped"
