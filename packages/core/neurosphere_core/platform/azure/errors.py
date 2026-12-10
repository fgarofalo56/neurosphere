"""Azure SDK error translation (PRP-87 item 6): the mapping ``clients.errors`` used to hold.

``azure_error_translator`` follows the ``neurosphere_core.platform.errors.ErrorTranslator``
Protocol and is registered with ``neurosphere_core.clients.errors`` when
``neurosphere_core.platform.azure`` is imported. Messages never echo SDK text.
"""

from __future__ import annotations

from azure.core.exceptions import (
    ClientAuthenticationError,
    HttpResponseError,
    ServiceRequestError,
    ServiceResponseError,
)
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from azure.eventhub import exceptions as eh

from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    NeuroSphereError,
    RateLimitedError,
    StaleVersionError,
)

__all__ = ["AzureErrorTranslator", "azure_error_translator"]


def _retry_after_seconds(exc: HttpResponseError) -> int:
    headers = getattr(exc, "headers", None) or {}
    raw = headers.get("x-ms-retry-after-ms") if hasattr(headers, "get") else None
    try:
        return max(1, int(float(raw) / 1000)) if raw is not None else 1
    except (TypeError, ValueError):
        return 1


def _from_status(exc: HttpResponseError) -> NeuroSphereError | None:
    status = exc.status_code
    if status in (401, 403):
        return ForbiddenError(f"dependency denied the request (HTTP {status})")
    if status == 412:
        return StaleVersionError("precondition failed (ETag mismatch)")
    if status == 429:
        return RateLimitedError(_retry_after_seconds(exc), "dependency throttled the request")
    if status is not None and (status == 408 or status >= 500):
        return DependencyTransientError(f"dependency error (HTTP {status})", reason="http_5xx")
    return None


class AzureErrorTranslator:
    """Maps Azure Core, Cosmos and Event Hubs failures to the PRP-01 taxonomy."""

    def translate(self, exc: BaseException) -> NeuroSphereError | None:
        if isinstance(exc, ClientAuthenticationError | eh.AuthenticationError):
            return ForbiddenError("credential rejected by dependency")
        if isinstance(exc, HttpResponseError):
            return _from_status(exc)
        if isinstance(
            exc,
            ServiceRequestError
            | ServiceResponseError
            | eh.ConnectError
            | eh.ConnectionLostError
            | eh.OperationTimeoutError
            | eh.OwnershipLostError
            | eh.EventHubError
            | TimeoutError
            | ConnectionError,
        ):
            return DependencyTransientError(
                "dependency unreachable or timed out", reason="connection"
            )
        return None

    def is_not_found(self, exc: BaseException) -> bool:
        """Exactly what ``except CosmosResourceNotFoundError`` matched before the registry."""
        return isinstance(exc, CosmosResourceNotFoundError)


azure_error_translator = AzureErrorTranslator()
