"""Cosmos implementation of the policy-admin repository (PRP-87 item 6 split from policy_admin)."""

from __future__ import annotations

import builtins
from collections.abc import Mapping, Sequence
from typing import Any, Final

from azure.cosmos.aio import ContainerProxy, CosmosClient
from azure.cosmos.exceptions import CosmosBatchOperationError, CosmosResourceNotFoundError
from pydantic import ValidationError

from neurosphere_core.auth.scope.cosmos_repository import DEFAULT_POLICY_CONTAINER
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
from neurosphere_core.errors import (
    DependencyTransientError,
    StaleVersionError,
)

_PRINCIPAL_DOC_TYPE: Final = "principal_policy"
_HEAD_RETRIES: Final = 3


def _strip_system_properties(raw: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in raw.items() if not k.startswith("_")}


def _validated(raw: Mapping[str, Any]) -> PrincipalPolicy:
    try:
        return PrincipalPolicy.model_validate(_strip_system_properties(raw))
    except ValidationError as exc:
        raise DependencyTransientError(
            "policy document failed validation",
            reason="policy_document_invalid",
            upstream_invalid=True,
        ) from exc


class CosmosPolicyAdminRepository:
    """:class:`PolicyAdminRepository` on the ``policy`` container (partition ``/customer_id``).

    The principal write and the head bump are one transactional batch in the customer's
    partition. The head is replaced under its own ETag (or created when absent), so two admins
    writing different principals at once cannot both bump from the same version: the loser's
    batch fails as a whole and is retried (head conflicts only, a bounded number of times). A
    principal precondition failure is never retried: it is ``stale_version`` to the caller.
    """

    def __init__(self, container: ContainerProxy) -> None:
        self._container = container

    @classmethod
    def from_client(
        cls, client: CosmosClient, *, database: str, container: str = DEFAULT_POLICY_CONTAINER
    ) -> CosmosPolicyAdminRepository:
        return cls(client.get_database_client(database).get_container_client(container))

    async def _read_raw(self, item_id: str, customer_id: str) -> dict[str, Any] | None:
        try:
            return await self._container.read_item(item=item_id, partition_key=customer_id)
        except CosmosResourceNotFoundError:
            return None
        except Exception as exc:
            raise _unavailable() from exc

    async def get_with_etag(
        self, customer_id: str, principal_id: str
    ) -> tuple[PrincipalPolicy, str] | None:
        raw = await self._read_raw(principal_document_id(principal_id), customer_id)
        if raw is None:
            return None
        doc = _validated(raw)
        if doc.customer_id != customer_id or doc.principal_id != principal_id:
            raise DependencyTransientError(
                "policy document does not belong to the requested principal",
                reason="policy_document_invalid",
                upstream_invalid=True,
            )
        return doc, str(raw.get("_etag", ""))

    async def list_principals(
        self, customer_id: str, *, limit: int = DEFAULT_LIST_LIMIT
    ) -> builtins.list[PrincipalPolicy]:
        _check_limit(limit)
        sql = "SELECT TOP @limit * FROM c WHERE c.doc_type = @doc_type ORDER BY c.id ASC"
        params: builtins.list[dict[str, Any]] = [
            {"name": "@limit", "value": limit},
            {"name": "@doc_type", "value": _PRINCIPAL_DOC_TYPE},
        ]
        try:
            rows = [
                row
                async for row in self._container.query_items(
                    sql, parameters=params, partition_key=customer_id
                )
            ]
        except Exception as exc:
            raise _unavailable() from exc
        docs = [_validated(row) for row in rows]
        if any(d.customer_id != customer_id for d in docs):
            raise DependencyTransientError(
                "policy document partition mismatch",
                reason="policy_document_invalid",
                upstream_invalid=True,
            )
        return docs

    async def _head(self, customer_id: str) -> tuple[PolicyHead | None, str | None]:
        raw = await self._read_raw(POLICY_HEAD_ID, customer_id)
        if raw is None:
            return None, None
        try:
            head = PolicyHead.model_validate(_strip_system_properties(raw))
        except ValidationError as exc:
            raise DependencyTransientError(
                "policy head failed validation",
                reason="policy_document_invalid",
                upstream_invalid=True,
            ) from exc
        return head, str(raw.get("_etag", "")) or None

    def _operations(
        self,
        policy: PrincipalPolicy,
        if_match: str | None,
        head: PolicyHead,
        head_etag: str | None,
    ) -> Sequence[Any]:
        body = policy.model_dump(mode="json")
        head_body = head.model_dump(mode="json")
        principal_op: tuple[Any, ...] = (
            ("create", (body,))
            if if_match is None
            else ("replace", (policy.id, body), {"if_match_etag": if_match})
        )
        head_op: tuple[Any, ...] = (
            ("create", (head_body,))
            if head_etag is None
            else ("replace", (POLICY_HEAD_ID, head_body), {"if_match_etag": head_etag})
        )
        return [principal_op, head_op]

    async def put_principal_policy(self, policy: PrincipalPolicy, *, if_match: str | None) -> str:
        for _ in range(_HEAD_RETRIES):
            current, head_etag = await self._head(policy.customer_id)
            new_head = PolicyHead(
                customer_id=policy.customer_id,
                policy_version=next_policy_version(current.policy_version if current else None),
            )
            operations = self._operations(policy, if_match, new_head, head_etag)
            try:
                results = await self._container.execute_item_batch(
                    batch_operations=operations, partition_key=policy.customer_id
                )
            except CosmosBatchOperationError as exc:
                if exc.error_index == 0 and exc.status_code in (404, 409, 412):
                    raise _stale() from exc
                if exc.error_index == 1 and exc.status_code in (409, 412):
                    continue  # the head moved under us: re-read it and try again
                raise _unavailable() from exc
            except Exception as exc:
                raise _unavailable() from exc
            etag = str(results[0].get("eTag", "")) if results else ""
            if not etag:
                raise DependencyTransientError(
                    "policy store returned no ETag",
                    reason="policy_document_invalid",
                    upstream_invalid=True,
                )
            return etag
        raise StaleVersionError(
            "the policy head kept changing; retry the request", reason="policy_head_contended"
        )
