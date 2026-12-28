"""Registry keys through which one adapter package hands another its credentials (PRP-94).

The Kafka, object-store and PostgreSQL packages must not import the cloud identity package. They
look these keys up on the target's view of the backend registry when a client is built. Like
``platform.startup``, the keys are not ``PortName`` members: no builder asks for a Kafka token.

* :data:`KAFKA_AUTH`: an object with ``async token() -> str`` (SASL OAUTHBEARER);
* :data:`OBJECT_STORE_AUTH`: a botocore ``Credentials`` on AWS and Kubernetes, a ``google.auth``
  ``Credentials`` on GCP;
* :data:`KEY_WRAPPER`: the ``KeyWrapper`` of the target for interaction content;
* :data:`DATABRICKS_TOKEN`: ``async () -> str`` for the Databricks executor;
* :data:`ANALYTICS_POOL`: ``async () -> pool`` for the PostgreSQL analytics executor.

Import-light, no vendor SDK.
"""

from __future__ import annotations

from dataclasses import replace
from enum import StrEnum
from typing import Any, Final, cast

from neurosphere_core.platform.registry import BackendContext, Backends, PortName

__all__ = [
    "ANALYTICS_POOL",
    "DATABRICKS_TOKEN",
    "KAFKA_AUTH",
    "KEY_WRAPPER",
    "OBJECT_STORE_AUTH",
    "client_auth",
]


class _HookKey(StrEnum):
    kafka_auth = "hook_kafka_auth"
    object_store_auth = "hook_object_store_auth"
    key_wrapper = "hook_key_wrapper"
    databricks = "hook_databricks_bearer"
    analytics_pool = "hook_analytics_pool"


# Typed as ``PortName`` because the registry keys on the string value.
KAFKA_AUTH: Final = cast(PortName, _HookKey.kafka_auth)
OBJECT_STORE_AUTH: Final = cast(PortName, _HookKey.object_store_auth)
KEY_WRAPPER: Final = cast(PortName, _HookKey.key_wrapper)
DATABRICKS_TOKEN: Final = cast(PortName, _HookKey.databricks)
ANALYTICS_POOL: Final = cast(PortName, _HookKey.analytics_pool)


def client_auth(backends: Backends, key: PortName, ctx: BackendContext) -> Any | None:
    """What ``key`` supplies to a client of this target.

    ``None`` under ``NS_ENV=local`` (the local containers use no cloud identity) and when nothing
    is registered; the client's own rule then refuses a start outside local.
    """
    if ctx.settings.env == "local" or not backends.supports(key):
        return None
    # The options belong to the client's own port, not to the hook.
    changes: dict[str, Any] = {"options": {}} if hasattr(ctx, "options") else {}
    return backends.create(key, replace(ctx, **changes))
