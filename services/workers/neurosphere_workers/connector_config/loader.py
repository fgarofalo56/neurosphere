"""Read the stored connector config of one kind for the worker's customer (PRP-42).

Each read is bounded by a timeout. A store that cannot be read (unreachable, slow, throttled or
refusing) is retried with the bounded backoff of :data:`RETRY_POLICY` and then raises
:class:`ConnectorStoreUnavailableError`: an unreadable store is not the same as "no stored config".
A missing container and a row that fails validation are not retried and yield ``None``. Either
outcome writes ONE structured log line with the reason code ``connector_config_store_unavailable``.
Nothing about the store error, the document or any setting value is logged or chained.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Final

from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.admin import AdminConfigRepository
from neurosphere_core.clients import ClientLifetime, create_cosmos_client
from neurosphere_core.errors import DependencyTransientError, InvalidSchemaError

from neurosphere_workers.runtime.backends import WorkerPortName, select_worker_backends
from neurosphere_workers.runtime.backoff import BackoffPolicy, Sleep, retry_with_backoff

if TYPE_CHECKING:
    from neurosphere_workers.runtime.factories import RuntimeConfig

__all__ = [
    "RETRY_POLICY",
    "STORE_UNAVAILABLE",
    "ConnectorStoreUnavailableError",
    "load_stored_config",
    "open_repository",
]

STORE_UNAVAILABLE: Final = "connector_config_store_unavailable"
#: Four reads with waits of 1, 2 and 4 seconds. A role that still has nothing to run on is then
#: restarted by the supervisor with its own backoff.
RETRY_POLICY: Final = BackoffPolicy(base_delay_seconds=1.0, max_delay_seconds=4.0, max_attempts=4)
_log = logging.getLogger("neurosphere_workers.connector_config")


class ConnectorStoreUnavailableError(DependencyTransientError):
    """The connector config store could not be read within the retry budget."""


def _not_retryable(exc: Exception) -> bool:
    """A missing container or an invalid row: reading again gives the same answer."""
    if isinstance(exc, InvalidSchemaError):
        return True
    if isinstance(exc, DependencyTransientError):
        if exc.reason == "admin_config_document_invalid":
            return True
        return getattr(exc.__cause__, "status_code", None) == 404
    return False


def open_repository(cfg: RuntimeConfig, lifetime: ClientLifetime) -> AdminConfigRepository:
    """The ``admin_config`` repository on a client of this platform (raises if none)."""
    repository: AdminConfigRepository = select_worker_backends(cfg.settings).port(
        WorkerPortName.admin_config,
        cfg.settings,
        lifetime=lifetime,
        database=cfg.store.database,
        cosmos_account=cfg.store.cosmos_account,
        cloud=cfg.cloud,
        client_factory=create_cosmos_client,
    )
    return repository


def log_store_unavailable(kind: str) -> None:
    _log.warning(
        "connector config store unavailable",
        extra={
            "event": "worker.connector_config_store_unavailable",
            "reason": STORE_UNAVAILABLE,
            "connector_kind": kind,
        },
    )


async def load_stored_config(
    repository: AdminConfigRepository,
    customer_id: str,
    kind: str,
    *,
    timeout_seconds: float,
    sleep: Sleep = asyncio.sleep,
) -> ConnectorConfig | None:
    """The one active stored config of ``kind``; ``None`` when there is none to use.

    Raises :class:`ConnectorStoreUnavailableError` when the store stays unreadable.
    """

    async def read() -> ConnectorConfig | None:
        try:
            documents = await asyncio.wait_for(
                repository.list_by_kind(customer_id, "connector_config"), timeout_seconds
            )
        except Exception as exc:
            if _not_retryable(exc):
                log_store_unavailable(kind)
                return None
            raise DependencyTransientError(reason=STORE_UNAVAILABLE) from None
        for document in documents:
            body = document.body
            if isinstance(body, ConnectorConfig) and body.connector_kind == kind:
                return body
        return None

    try:
        return await retry_with_backoff(read, RETRY_POLICY, sleep=sleep, rng=lambda: 1.0)
    except DependencyTransientError:
        log_store_unavailable(kind)
        raise ConnectorStoreUnavailableError(
            "connector config store unavailable", reason=STORE_UNAVAILABLE
        ) from None
