"""Policy and policy administration on PostgreSQL: the ``policy`` table, one partition per customer.

Same contract and reason codes as the Cosmos repositories. A missing document is ``None`` (no
grants, so deny). EVERY other failure, including a refused login or a missing privilege, is
``dependency_transient`` with ``policy_store_unavailable``: an unreadable policy store is an
outage, never an allow and never an empty scope. A document that does not validate, or that names
another customer or principal, is ``policy_document_invalid``.
"""

from __future__ import annotations

import builtins
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Final

from neurosphere_core.auth.scope.policy import (
    POLICY_HEAD_ID,
    PolicyHead,
    PrincipalPolicy,
    principal_document_id,
)
from neurosphere_core.auth.scope.policy_admin_common import (
    DEFAULT_LIST_LIMIT,
    _check_limit,  # pyright: ignore[reportPrivateUsage]
    _stale,  # pyright: ignore[reportPrivateUsage]
    _unavailable,  # pyright: ignore[reportPrivateUsage]
    next_policy_version,
)
from neurosphere_core.errors import DependencyTransientError, NotFoundError, StaleVersionError
from pydantic import BaseModel, ValidationError

from neurosphere_adapters_postgres.collection import ETAG_FIELD, Document, PgCollection, PgQuery

if TYPE_CHECKING:
    from neurosphere_adapters_postgres.pool import PgDatabase

__all__ = [
    "MAX_HEAD_ATTEMPTS",
    "POLICY_CONTAINER",
    "PostgresPolicyAdminRepository",
    "PostgresPolicyRepository",
]

# The Cosmos modules define the same values. Importing them here would load the Azure SDK, so a
# test pins the equality instead.
POLICY_CONTAINER: Final = "policy"
MAX_HEAD_ATTEMPTS: Final = 3
PRINCIPAL_DOC_TYPE: Final = "principal_policy"


class _PrincipalConflictError(Exception):
    """The principal is stale, missing or already there. Rolls back; never retried."""


class _HeadMovedError(Exception):
    """Another writer changed or created the head. Rolls back; retried."""


def _invalid(detail: str) -> DependencyTransientError:
    return DependencyTransientError(detail, reason="policy_document_invalid", upstream_invalid=True)


def _validated[M: BaseModel](model: type[M], raw: Mapping[str, Any]) -> M:
    try:
        return model.model_validate({k: v for k, v in raw.items() if not k.startswith("_")})
    except ValidationError as exc:
        raise _invalid("policy document failed validation") from exc


def _collection(db: PgDatabase) -> PgCollection:
    return PgCollection(db, POLICY_CONTAINER, fields=("id", "doc_type"))


async def _read(rows: PgCollection, customer_id: str, document_id: str) -> Document | None:
    try:
        return await rows.get({"customer_id": customer_id}, document_id)
    except Exception as exc:
        raise _unavailable() from exc


async def _read_principal(
    rows: PgCollection, customer_id: str, principal_id: str
) -> tuple[PrincipalPolicy, str] | None:
    raw = await _read(rows, customer_id, principal_document_id(principal_id))
    if raw is None:
        return None
    policy = _validated(PrincipalPolicy, raw)
    # The document id holds only the pseudonym, so it does not prove whose document this is.
    if policy.customer_id != customer_id or policy.principal_id != principal_id:
        raise _invalid("policy document does not belong to the requested principal")
    return policy, raw[ETAG_FIELD]


class PostgresPolicyRepository:
    """``PolicyRepository``: the read side used by scope derivation."""

    def __init__(self, db: PgDatabase) -> None:
        self._rows = _collection(db)

    async def get_policy_head(self, customer_id: str) -> PolicyHead | None:
        raw = await _read(self._rows, customer_id, POLICY_HEAD_ID)
        if raw is None:
            return None
        head = _validated(PolicyHead, raw)
        if head.customer_id != customer_id:
            raise _invalid("policy head partition mismatch")
        return head

    async def get_principal_policy(
        self, customer_id: str, principal_id: str
    ) -> PrincipalPolicy | None:
        found = await _read_principal(self._rows, customer_id, principal_id)
        return None if found is None else found[0]


class PostgresPolicyAdminRepository:
    """``PolicyAdminRepository``: the principal write and the head bump are one transaction.

    The head is read BEFORE the transaction and written under that ETag, so a concurrent change is
    detected, not hidden by a lock: the loser rolls back both rows and retries from the new head,
    at most ``MAX_HEAD_ATTEMPTS`` times in total, then ``policy_head_contended``. With no head yet
    it is created: of two concurrent first writers the second waits on the primary key, sees the
    head the first one committed, and retries on top of it.

    Every transaction writes the principal first and the head second, so writers cannot deadlock.
    """

    def __init__(self, db: PgDatabase) -> None:
        self._rows = _collection(db)

    async def get_with_etag(
        self, customer_id: str, principal_id: str
    ) -> tuple[PrincipalPolicy, str] | None:
        return await _read_principal(self._rows, customer_id, principal_id)

    async def list_principals(
        self, customer_id: str, *, limit: int = DEFAULT_LIST_LIMIT
    ) -> builtins.list[PrincipalPolicy]:
        _check_limit(limit)
        query = PgQuery(limit=limit, eq=(("doc_type", PRINCIPAL_DOC_TYPE),), order="id")
        try:
            found = await self._rows.query({"customer_id": customer_id}, query)
        except Exception as exc:
            raise _unavailable() from exc
        policies = [_validated(PrincipalPolicy, raw) for raw in found]
        if any(policy.customer_id != customer_id for policy in policies):
            raise _invalid("policy document partition mismatch")
        return policies

    async def _head(self, customer_id: str) -> tuple[PolicyHead | None, str | None]:
        raw = await _read(self._rows, customer_id, POLICY_HEAD_ID)
        return (None, None) if raw is None else (_validated(PolicyHead, raw), raw[ETAG_FIELD])

    async def _write_both(
        self,
        policy: PrincipalPolicy,
        if_match: str | None,
        head: PolicyHead,
        head_etag: str | None,
    ) -> str:
        body = policy.model_dump(mode="json")
        head_body = head.model_dump(mode="json")
        async with self._rows.transaction({"customer_id": policy.customer_id}) as transaction:
            # AlreadyExistsError is a StaleVersionError, so each clause covers the create as well.
            try:
                if if_match is None:
                    written = await transaction.insert(body)
                else:
                    written = await transaction.replace(body, if_match=if_match)
            except (StaleVersionError, NotFoundError) as exc:
                raise _PrincipalConflictError from exc
            try:
                if head_etag is None:
                    await transaction.insert(head_body)
                else:
                    await transaction.replace(head_body, if_match=head_etag)
            except StaleVersionError as exc:
                raise _HeadMovedError from exc
        return written[ETAG_FIELD]

    async def put_principal_policy(self, policy: PrincipalPolicy, *, if_match: str | None) -> str:
        for _ in range(MAX_HEAD_ATTEMPTS):
            current, head_etag = await self._head(policy.customer_id)
            head = PolicyHead(
                customer_id=policy.customer_id,
                policy_version=next_policy_version(current.policy_version if current else None),
            )
            try:
                return await self._write_both(policy, if_match, head, head_etag)
            except _PrincipalConflictError as exc:
                raise _stale() from exc
            except _HeadMovedError:
                continue
            except Exception as exc:
                raise _unavailable() from exc
        raise StaleVersionError(
            "the policy head kept changing; retry the request", reason="policy_head_contended"
        )
