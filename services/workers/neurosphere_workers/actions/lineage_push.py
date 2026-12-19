"""Lineage push-back write targets (PRP-121): which ``lineage_push`` connectors are registered.

``lineage_push`` writes NeuroSphere's agent-to-data lineage into a customer catalog through the
one action executor. A target is registered only where create, read-back and delete were
verified (owner decision GD-35; ``docs/connectors/verification/unity-catalog.md``):

- Unity Catalog: the connector (``UnityLineagePushConnector``) is built against a
  ``UnityLineageApi`` port. The Databricks REST paths for external metadata and external lineage
  are documented only outside Microsoft Learn and were not verified, so no HTTP transport ships:
  without an injected ``unity_api`` the target is NOT registered (``unity_lineage_rest_unverified``)
  and ``lineage_push`` intents stay advisory. Government never registers it (no Unity Catalog in
  Azure Government).
- Purview: never built (owner decision 2026-12-18: Purview classic is retiring, end of support
  2027-11-12). The ``purview_lineage`` target type routes to a connector that is never registered.

``NS_LINEAGE_PUSH_ENABLED`` defaults to false: nothing is registered and every reason says so.
No setting here is secret; the workspace host is validated by DNS-label suffix, never substring.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Final, Literal

from neurosphere_connector.write import WriteTargetRegistry
from neurosphere_core.actions.targets import UNITY_LINEAGE_CONNECTOR
from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

if TYPE_CHECKING:
    from neurosphere_connector_unity_catalog.lineage_push import UnityLineageApi

__all__ = [
    "LINEAGE_PUSH_DISABLED",
    "PURVIEW_RETIRING",
    "UNITY_GOVERNMENT",
    "UNITY_REST_UNVERIFIED",
    "UNITY_WORKSPACE_INVALID",
    "LineagePushSettings",
    "LineagePushSystem",
    "build_lineage_push_targets",
    "load_lineage_push_settings",
    "unavailable_reason",
]

logger = logging.getLogger("neurosphere.workers.actions")

LineagePushSystem = Literal["unity_catalog", "purview"]

LINEAGE_PUSH_DISABLED: Final = "lineage_push_disabled"
UNITY_GOVERNMENT: Final = "unity_catalog_not_supported_in_government"
UNITY_WORKSPACE_INVALID: Final = "lineage_push_unity_workspace_unconfigured"
UNITY_REST_UNVERIFIED: Final = "unity_lineage_rest_unverified"
PURVIEW_RETIRING: Final = "retiring (end of support 2027-11-12)"


class LineagePushSettings(BaseSettings):
    """``NS_LINEAGE_PUSH_*``: OFF by default. No value here is secret."""

    model_config = SettingsConfigDict(env_prefix="NS_LINEAGE_PUSH_", frozen=True, extra="ignore")

    enabled: bool = False
    unity_workspace_host: str | None = None
    #: Recorded for the operator; the Purview target is never built (retiring).
    purview_account: str | None = None


def load_lineage_push_settings() -> LineagePushSettings:
    """``NS_LINEAGE_PUSH_*``; a malformed value raises ``ValueError``."""
    try:
        return LineagePushSettings()
    except ValidationError:
        raise ValueError("lineage push settings are invalid") from None


def _workspace(settings: LineagePushSettings) -> str | None:
    # Lazy: the connector package is imported only when a target could be built.
    from neurosphere_connector_unity_catalog.hosts import workspace_host

    return workspace_host(settings.unity_workspace_host)


def unavailable_reason(
    system: str,
    *,
    cloud: str,
    settings: LineagePushSettings,
    unity_api_present: bool = False,
) -> str | None:
    """Why ``system`` cannot be pushed to here; ``None`` when a connector can be registered.

    The text is a fixed reason code (never a setting value); the labels page shows it as
    "push-back not available for <system>: <reason>".
    """
    if system == "purview":
        return PURVIEW_RETIRING
    if system != "unity_catalog":
        return "lineage_push_target_unknown"
    if cloud != "commercial":
        return UNITY_GOVERNMENT
    if not settings.enabled:
        return LINEAGE_PUSH_DISABLED
    if _workspace(settings) is None:
        return UNITY_WORKSPACE_INVALID
    if not unity_api_present:
        return UNITY_REST_UNVERIFIED
    return None


def _skipped(reason: str) -> None:
    logger.warning(
        "write target not registered: lineage_push (%s)",
        reason,
        extra={"event": "write_target.skipped", "target": "lineage_push", "reason": reason},
    )


def build_lineage_push_targets(
    registry: WriteTargetRegistry,
    *,
    cloud: str,
    settings: LineagePushSettings | None = None,
    unity_api: UnityLineageApi | None = None,
) -> tuple[str, ...]:
    """Register the verified ``lineage_push`` connectors into ``registry``; returns their names.

    ``unity_api`` is the Unity external-lineage transport (tests inject a fake). Disabled (the
    default) registers nothing silently; an enabled target that cannot be built is skipped with
    a logged reason code, so the kind stays advisory. Never registers twice.
    """
    try:
        config = settings if settings is not None else load_lineage_push_settings()
    except ValueError:
        _skipped("lineage_push_settings_invalid")
        return ()
    if not config.enabled:
        return ()
    reason = unavailable_reason(
        "unity_catalog", cloud=cloud, settings=config, unity_api_present=unity_api is not None
    )
    if reason is not None or unity_api is None:
        _skipped(reason or UNITY_REST_UNVERIFIED)
        return ()
    if registry.holds(UNITY_LINEAGE_CONNECTOR):
        _skipped("write_target_duplicate")
        return ()
    from neurosphere_connector_unity_catalog.lineage_push import UnityLineagePushConnector

    registry.register(UnityLineagePushConnector(unity_api, cloud=cloud))
    logger.info(
        "write target registered: %s",
        UNITY_LINEAGE_CONNECTOR,
        extra={
            "event": "write_target.registered",
            "target": "lineage_push",
            "connector": UNITY_LINEAGE_CONNECTOR,
        },
    )
    return (UNITY_LINEAGE_CONNECTOR,)
