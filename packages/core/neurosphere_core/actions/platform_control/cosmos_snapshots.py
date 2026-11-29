"""Cosmos NoSQL :class:`PriorStateStore` over ``platform_control_snapshots`` (PRP-108).

Partition key ``/customer_id`` (as declared in ``stores/containers.py``), per-item TTL. One
document per snapshot: ``id`` is the snapshot key (``<action_kind>:<intent_id>``), ``payload``
the canonical JSON of the prior state (ids, states, modes and policy bodies; never captured
content or detector matches) and ``ttl`` the per-item expiry (90 days by default: long enough to
roll back any change the executor can still be asked to undo, short enough that prior
configuration does not pile up).

``put`` is a create. On a 409 the existing document is read and compared: identical content is
an idempotent no-op (a retried pass of one intent), different content is ``stale_version``
reason ``prior_state_conflict`` (the target moved between two attempts of one intent); an
existing document is never replaced. ``get`` is a point read; absent is ``None``. A 429 is
``rate_limited``; every other failure is ``dependency_transient``
(``prior_state_store_unavailable``); messages never echo SDK text or documents.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Final, NoReturn

from azure.cosmos import PartitionKey
from azure.cosmos.aio import ContainerProxy, CosmosClient, DatabaseProxy
from azure.cosmos.exceptions import (
    CosmosHttpResponseError,
    CosmosResourceExistsError,
    CosmosResourceNotFoundError,
)

from neurosphere_core.actions.platform_control.protocol import PRIOR_STATE_CONFLICT
from neurosphere_core.actions.platform_control.snapshots import JSONValue, check_key
from neurosphere_core.errors import (
    DependencyTransientError,
    NeuroSphereError,
    RateLimitedError,
    StaleVersionError,
)

__all__ = [
    "DEFAULT_SNAPSHOT_CONTAINER",
    "DEFAULT_SNAPSHOT_TTL_SECONDS",
    "SNAPSHOT_PARTITION_KEY_PATH",
    "CosmosPriorStateStore",
    "create_snapshot_container",
]

DEFAULT_SNAPSHOT_CONTAINER: Final = "platform_control_snapshots"
SNAPSHOT_PARTITION_KEY_PATH: Final = "/customer_id"
#: Snapshots expire 90 days after they were written.
DEFAULT_SNAPSHOT_TTL_SECONDS: Final = 90 * 24 * 3600
_UNAVAILABLE: Final = "prior_state_store_unavailable"
_INVALID: Final = "prior_state_record_invalid"


def _canonical(payload: Mapping[str, JSONValue]) -> str:
    return json.dumps(dict(payload), separators=(",", ":"), sort_keys=True, allow_nan=False)


async def create_snapshot_container(
    database: DatabaseProxy, container_id: str = DEFAULT_SNAPSHOT_CONTAINER
) -> ContainerProxy:
    """Create (or open) the snapshot container with per-item TTL enabled (emulator and tests)."""
    return await database.create_container_if_not_exists(
        id=container_id,
        partition_key=PartitionKey(path=SNAPSHOT_PARTITION_KEY_PATH),
        default_ttl=-1,
    )


def _raise_mapped(exc: Exception) -> NoReturn:
    if isinstance(exc, NeuroSphereError):
        raise exc
    if isinstance(exc, CosmosHttpResponseError) and exc.status_code == 429:
        raise RateLimitedError(1, "prior-state store throttled the request") from exc
    raise DependencyTransientError("prior-state store unavailable", reason=_UNAVAILABLE) from exc


def _invalid() -> DependencyTransientError:
    return DependencyTransientError(
        "stored prior-state snapshot failed validation", reason=_INVALID, upstream_invalid=True
    )


def _conflict() -> StaleVersionError:
    return StaleVersionError(
        "a different prior state is already recorded for this intent",
        reason=PRIOR_STATE_CONFLICT,
    )


class CosmosPriorStateStore:
    """Create-only :class:`~neurosphere_core.actions.platform_control.PriorStateStore`."""

    def __init__(
        self, container: ContainerProxy, *, ttl_seconds: int = DEFAULT_SNAPSHOT_TTL_SECONDS
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        self._container = container
        self._ttl = ttl_seconds

    @classmethod
    def from_client(
        cls,
        client: CosmosClient,
        *,
        database: str,
        container: str = DEFAULT_SNAPSHOT_CONTAINER,
        ttl_seconds: int = DEFAULT_SNAPSHOT_TTL_SECONDS,
    ) -> CosmosPriorStateStore:
        return cls(
            client.get_database_client(database).get_container_client(container),
            ttl_seconds=ttl_seconds,
        )

    async def put(self, customer_id: str, key: str, payload: Mapping[str, JSONValue]) -> None:
        doc = _canonical(payload)
        body: dict[str, Any] = {
            "id": check_key(key),
            "customer_id": customer_id,
            "payload": doc,
            "ttl": self._ttl,
        }
        try:
            await self._container.create_item(body=body)
            return
        except CosmosResourceExistsError:
            pass
        except Exception as exc:
            _raise_mapped(exc)
        existing = await self._read(customer_id, key)
        if existing is None:  # expired between the conflict and the read
            raise DependencyTransientError("prior-state store unavailable", reason=_UNAVAILABLE)
        if existing != doc:
            raise _conflict()

    async def get(self, customer_id: str, key: str) -> Mapping[str, JSONValue] | None:
        doc = await self._read(customer_id, check_key(key))
        if doc is None:
            return None
        try:
            loaded = json.loads(doc)
        except ValueError:
            raise _invalid() from None
        if not isinstance(loaded, dict):
            raise _invalid()
        result: dict[str, JSONValue] = loaded
        return result

    async def _read(self, customer_id: str, key: str) -> str | None:
        try:
            row = await self._container.read_item(item=key, partition_key=customer_id)
        except CosmosResourceNotFoundError:
            return None
        except Exception as exc:
            _raise_mapped(exc)
        if not isinstance(row, Mapping):
            raise _invalid()
        doc = row.get("payload")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if not isinstance(doc, str) or row.get("customer_id") != customer_id:  # pyright: ignore[reportUnknownMemberType]
            raise _invalid()
        return doc
