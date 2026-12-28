"""``CapturePolicyStore`` on ``interaction_capture_policies`` (partition ``customer_id``).

The document shape, the conflict errors and the validation are those of
``neurosphere_core.interactions.policy_store``, which also holds the Cosmos store.
"""

from __future__ import annotations

import builtins
from typing import Any, Final

from neurosphere_core.errors import NotFoundError, StaleVersionError
from neurosphere_core.interactions import policy_store as rules
from neurosphere_core.interactions.policy import CapturePolicy
from neurosphere_core.platform.errors import AlreadyExistsError

from neurosphere_adapters_postgres.collection import (
    ETAG_FIELD,
    Partition,
    PgCollection,
    PgQuery,
)
from neurosphere_adapters_postgres.dataplane.common import store_errors
from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = ["PgCapturePolicyStore"]

_from_row = rules._from_row  # pyright: ignore[reportPrivateUsage]
_body = rules._body  # pyright: ignore[reportPrivateUsage]
_check_limit = rules._check_limit  # pyright: ignore[reportPrivateUsage]
_ambiguous = rules._ambiguous  # pyright: ignore[reportPrivateUsage]
_exists = rules._exists  # pyright: ignore[reportPrivateUsage]
_modified = rules._modified  # pyright: ignore[reportPrivateUsage]
_FIELDS: Final = ("id", "doc_type")


def _partition(customer_id: str) -> Partition:
    return {"customer_id": customer_id}


def _unavailable() -> Any:
    return store_errors(
        rules.CAPTURE_POLICY_STORE_UNAVAILABLE, "capture policy store is unavailable"
    )


class PgCapturePolicyStore:
    def __init__(self, db: PgDatabase) -> None:
        self._rows = PgCollection(
            db,
            rules.DEFAULT_CAPTURE_POLICY_CONTAINER,
            fields=_FIELDS,
            allow_cross_partition=True,
        )

    async def get(
        self, policy_id: str, *, customer_id: str | None = None
    ) -> rules.StoredCapturePolicy | None:
        with _unavailable():
            if customer_id is not None:
                row = await self._rows.get(_partition(customer_id), policy_id)
                if row is None or row.get("doc_type") != rules.DOC_TYPE:
                    return None
                return _from_row(row)
            query = PgQuery(limit=2, eq=(("id", policy_id), ("doc_type", rules.DOC_TYPE)))
            rows = await self._rows.query_everything(query)
        if len(rows) > 1:
            raise _ambiguous()
        return _from_row(rows[0]) if rows else None

    async def list(
        self, *, customer_id: str | None = None, limit: int = rules.DEFAULT_LIST_LIMIT
    ) -> builtins.list[rules.StoredCapturePolicy]:
        _check_limit(limit)
        query = PgQuery(limit=limit, eq=(("doc_type", rules.DOC_TYPE),), order="id")
        with _unavailable():
            if customer_id is None:
                rows = await self._rows.query_everything(query)
            else:
                rows = await self._rows.query(_partition(customer_id), query)
        stored = [_from_row(row) for row in rows]
        stored.sort(key=lambda s: (s.policy.customer, s.policy.policy_id))
        return stored

    async def create(self, policy: CapturePolicy) -> rules.StoredCapturePolicy:
        try:
            with _unavailable():
                row = await self._rows.insert(_partition(policy.customer), _body(policy))
        except AlreadyExistsError:
            raise _exists() from None
        return _from_row(row)

    async def replace(self, policy: CapturePolicy, *, if_match: str) -> rules.StoredCapturePolicy:
        try:
            with _unavailable():
                row = await self._rows.replace(
                    _partition(policy.customer), _body(policy), if_match=if_match
                )
        except (StaleVersionError, NotFoundError):
            raise _modified() from None
        assert ETAG_FIELD in row
        return _from_row(row)
