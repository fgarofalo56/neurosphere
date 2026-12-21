"""Embedding provider composition and the optional ``embedding`` component (PRP-135).

Runs before ``data`` so the catalog search composition can ask for the provider. Settings are the
``NS_EMBEDDING_*`` variables (see ``neurosphere_core.search.embedding.settings``).

* ``NS_EMBEDDING_PROVIDER`` unset or ``none``: nothing is constructed, no credential is requested
  and the component is ``disabled``.
* ``fixture``: deterministic hash vectors, no network (test and local use only); ``ok``.
* ``endpoint``: the operator-approved deployment. It is constructed only when the capability
  matrix row for the model, cloud, region and SKU is supported and the endpoint host belongs to
  the deployment's own cloud; otherwise the component is ``disabled`` and the reason (for example
  ``embedding_capability_unavailable``) is on ``app.state.embedding_runtime`` and in the log. A
  Government deployment never falls back to a Commercial host.

A disabled embedding provider is never a readiness failure: search simply stays lexical.
Malformed settings fail the component with ``embedding_settings_invalid``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Final

from neurosphere_core.search.embedding import (
    EmbeddingBudget,
    EmbeddingService,
    EmbeddingSettings,
    select_provider,
)
from pydantic import ValidationError

from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import BuildContext, BuilderSpec, SharedKey

__all__ = ["BUILDER", "COMPONENTS", "EMBEDDING_RUNTIME", "EmbeddingRuntime", "build"]

COMPONENTS: Final = ("embedding",)
_NAME: Final = "embedding"
_log = logging.getLogger("neurosphere_api.runtime")


@dataclass(frozen=True, slots=True)
class EmbeddingRuntime:
    """What was composed. ``service`` is ``None`` while the provider is off or disabled."""

    service: EmbeddingService | None
    provider: str
    #: Why the provider is disabled (``None`` when it is simply not configured, or enabled).
    reason: str | None = None


EMBEDDING_RUNTIME: Final[SharedKey[EmbeddingRuntime]] = SharedKey("embedding_runtime")


def _credential(ctx: BuildContext) -> object:
    credential = ctx.port(
        ApiPortName.credential,
        authority=ctx.settings.cloud_profile.login_host,
        exclude_environment_credential=ctx.settings.env != "local",
    )
    ctx.lifetime.register(credential)  # type: ignore[arg-type]  # closes via close()
    return credential


def _publish(ctx: BuildContext, runtime: EmbeddingRuntime) -> None:
    ctx.app.state.embedding_runtime = runtime
    ctx.publish(EMBEDDING_RUNTIME, runtime)


def build(ctx: BuildContext) -> None:
    try:
        settings = EmbeddingSettings()
    except ValidationError:
        _publish(ctx, EmbeddingRuntime(None, "none", "embedding_settings_invalid"))
        ctx.failed(_NAME, "embedding_settings_invalid")
        return
    if settings.provider == "none":
        _publish(ctx, EmbeddingRuntime(None, "none"))
        ctx.disabled(_NAME)
        return
    cloud = ctx.settings.cloud_profile.cloud.value
    credential = _credential(ctx) if settings.provider == "endpoint" else None
    decision = select_provider(
        settings,
        cloud=cloud,  # type: ignore[arg-type]  # "commercial" or "government"
        credential=credential,  # type: ignore[arg-type]
    )
    if not decision.provider.enabled:
        reason = decision.reason or "embedding_disabled"
        _publish(ctx, EmbeddingRuntime(None, settings.provider, reason))
        ctx.disabled(_NAME)
        _log.warning("component %s disabled: %s", _NAME, reason)
        return
    service = EmbeddingService(
        decision.provider,
        EmbeddingBudget(
            max_per_refresh=settings.max_items_per_refresh,
            max_per_day=settings.max_items_per_day,
        ),
    )
    _publish(ctx, EmbeddingRuntime(service, settings.provider))
    ctx.ok(_NAME)


BUILDER: Final = BuilderSpec("embedding", COMPONENTS, build)
