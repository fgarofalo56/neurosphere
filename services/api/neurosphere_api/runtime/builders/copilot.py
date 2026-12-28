"""Copilot builder (PRP-29 item 8): ``NS_COPILOT_*`` settings to a managed-identity adapter.

``copilot`` is OPTIONAL. States:

* ``NS_COPILOT_MODE=disabled`` (default): ``disabled``; the copilot routes keep answering 503
  ``copilot_unconfigured`` and readiness reports ``composition.copilot.disabled`` (not blocking).
* ``approved_endpoint`` / ``foundry_agent``: the endpoint must belong to the deployment's cloud
  (``require_endpoint``: a Government deployment never calls a Commercial host and vice versa),
  then the existing capability-matrix gating (``resolve_adapters`` for ``NS_COPILOT_REGION`` and
  ``NS_COPILOT_MODEL_FEATURE``) must enable the adapter, and ``create_adapter`` builds
  ``ApprovedEndpointAdapter`` / ``FoundryAgentAdapter`` with an aio ``DefaultAzureCredential``
  (the environment credential is excluded outside ``NS_ENV=local``; no key is ever read). The
  conversation store is ``CosmosConversationStore`` (``copilot_conversations``), and
  ``configure_copilot`` installs both. Chat drafts through the PRP-17 ``app.state`` action plane,
  i.e. the ONE ``ACTION_SERVICE`` the planes builder published (``get_optional_action_plane``).
* ``openai_compatible`` / ``bedrock`` / ``vertex`` (PRP-95, ``NS_PLATFORM`` other than azure):
  the host of ``NS_COPILOT_ENDPOINT`` must be listed in ``NS_COPILOT_APPROVED_HOSTS``,
  ``NS_COPILOT_DEPLOYMENT`` is the provider's model id, and the matrix needs a row for the
  platform. The token provider (``bedrock``: the platform's AWS credentials) comes from the
  platform's backend.
* ``recorded`` (PRP-78 item 6): the scripted demo adapter, ``NS_ENV=local`` ONLY (owner decision
  D15); any other environment is ``failed("misconfigured")``. No endpoint, no credential. It is
  selectable from the environment alone: a stored ``copilot`` setting only keeps an env adapter
  mode and defaults to ``approved_endpoint`` when the env mode is ``disabled``.
* A mode with a missing or invalid endpoint, deployment, region or model feature is
  ``failed("misconfigured")``; a wrong-cloud or unapproved endpoint fails with
  ``require_endpoint``'s reason (``endpoint_cloud_mismatch``, ``endpoint_not_approved``...); an
  adapter the matrix does not enable fails with the matrix reason. ``status.py``: an optional
  component that FAILED blocks readiness (503 naming ``copilot``); only ``disabled`` does not.

Settings (wire contract, plus the gating inputs ``resolve_adapters`` needs): ``NS_COPILOT_MODE``,
``NS_COPILOT_ENDPOINT``, ``NS_COPILOT_DEPLOYMENT``, ``NS_COPILOT_API_VERSION``,
``NS_COPILOT_REGION``, ``NS_COPILOT_MODEL_FEATURE``, ``NS_COPILOT_SKU`` and
``NS_COPILOT_OAUTH_SCOPE`` (an explicit token scope, required by Foundry in Government), and
``NS_COPILOT_APPROVED_HOSTS`` (comma-separated exact hostnames, used off Azure only).

Refusal: any environment variable named ``NS_COPILOT_*`` whose name contains ``KEY``, ``SECRET``
or ``PASSWORD`` refuses startup with :class:`CopilotCredentialConfigError` (names only are
inspected, never values). It derives from ``BaseException`` on purpose: the composition root
turns every ``Exception`` from a builder into a readiness failure, but a credential in
configuration is a hard refusal, like a CORS wildcard, not a degraded component.

Stored setting (PRP-45): a ``copilot`` setting in the startup snapshot (``STORED_SETTINGS``) is
passed as init arguments (endpoint, deployment, API version; ``enabled false`` is ``disabled``),
so it beats ``NS_COPILOT_*``; region, model feature, SKU and scope stay env. Restart to apply.

Tests pass a prebuilt adapter through ``CompositionOverrides.model_adapter`` (never a live
endpoint) and a conversation store through ``ctx.overrides.backend("copilot_conversation_store")``.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Any, Final, Literal

from fastapi import Request
from neurosphere_core.admin.runtime import copilot_init_args
from neurosphere_core.copilot.models import (
    AdapterConfig,
    ModelAdapter,
    RecordedDemoAdapter,
    create_adapter,
    resolve_adapters,
)
from neurosphere_core.copilot.models.endpoints import parse_approved_hosts, require_endpoint
from neurosphere_core.copilot.models.protocol import PORTABLE_ADAPTER_KINDS
from neurosphere_core.errors import CapabilityUnavailableError, DependencyTransientError
from neurosphere_core.platform.registry import PortName
from pydantic import ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_api.admin.system.stored import STORED_SETTINGS
from neurosphere_api.copilot import configure_copilot
from neurosphere_api.copilot.dependencies import get_copilot
from neurosphere_api.copilot.evidence import StoreEvidenceReader
from neurosphere_api.copilot.store import ConversationStore
from neurosphere_api.copilot.tooling import CopilotToolAuditor, build_tool_ports
from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.builders import (
    AGGREGATE_READER,
    CATALOG_REPOSITORY,
    BuildContext,
    BuilderSpec,
    ComponentUnavailableError,
)
from neurosphere_api.runtime.errors import StartupRefusedError
from neurosphere_api.runtime.status import is_reason_code

__all__ = [
    "BUILDER",
    "COMPONENTS",
    "ENV_PREFIX",
    "MISCONFIGURED",
    "CopilotCredentialConfigError",
    "CopilotRuntimeSettings",
    "build",
    "refuse_credential_shaped_env",
]

COMPONENTS: Final = ("copilot",)
ENV_PREFIX: Final = "NS_COPILOT_"
MISCONFIGURED: Final = "misconfigured"
_CREDENTIAL_MARKERS: Final = ("KEY", "SECRET", "PASSWORD")

CopilotMode = Literal[
    "disabled",
    "approved_endpoint",
    "foundry_agent",
    "openai_compatible",
    "bedrock",
    "vertex",
    "recorded",
]


class CopilotCredentialConfigError(StartupRefusedError):
    """A credential-shaped ``NS_COPILOT_*`` variable is set: startup is refused (see module)."""


def refuse_credential_shaped_env(*environs: Mapping[str, str]) -> None:
    """Raise :class:`CopilotCredentialConfigError` naming the offending variables (never values)."""
    offending: set[str] = set()
    for environ in environs:
        for name in environ:
            upper = name.upper()
            if upper.startswith(ENV_PREFIX) and any(m in upper for m in _CREDENTIAL_MARKERS):
                offending.add(upper)
    if offending:
        raise CopilotCredentialConfigError(
            "copilot uses a managed-identity credential; remove " + ", ".join(sorted(offending))
        )


class CopilotRuntimeSettings(BaseSettings):
    """``NS_COPILOT_*``. Holds no key, secret or connection-string field (identity is MI)."""

    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, frozen=True, extra="forbid")

    mode: CopilotMode = "disabled"
    endpoint: str | None = None
    deployment: str | None = None
    api_version: str | None = None
    region: str | None = None
    model_feature: str | None = None
    sku: str | None = None
    oauth_scope: str | None = None
    approved_hosts: str | None = None

    @field_validator(
        "endpoint",
        "deployment",
        "api_version",
        "region",
        "model_feature",
        "sku",
        "oauth_scope",
        "approved_hosts",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: Any) -> Any:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    def adapter_config(self) -> AdapterConfig:
        """The gating input for the configured mode; missing pieces are ``misconfigured``."""
        if self.mode in ("disabled", "recorded"):
            raise ValueError(f"{self.mode} has no adapter config")
        if not (self.endpoint and self.deployment and self.region and self.model_feature):
            raise ComponentUnavailableError(MISCONFIGURED)
        try:
            portable = self.mode in PORTABLE_ADAPTER_KINDS
            return AdapterConfig(
                kind=self.mode,
                endpoint=self.endpoint,
                deployment=None if portable else self.deployment,
                model_id=self.deployment if portable else None,
                model_feature=self.model_feature,
                sku=self.sku,
                api_version=self.api_version,
                oauth_scope=self.oauth_scope,
            )
        except ValidationError:
            raise ComponentUnavailableError(MISCONFIGURED) from None


def _reason(code: str | None, fallback: str) -> str:
    return code if code is not None and is_reason_code(code) else fallback


def _credential(ctx: BuildContext) -> Any:
    """Managed / workload identity; the developer chain only when ``NS_ENV=local``."""
    credential = ctx.port(
        ApiPortName.credential,
        authority=ctx.settings.cloud_profile.login_host,
        exclude_environment_credential=ctx.settings.env != "local",
    )
    ctx.lifetime.register(credential)  # type: ignore[arg-type]  # closes via close()
    return credential


def _token_provider(ctx: BuildContext) -> Any:
    """A ``TokenProvider`` over the credential above; the credential stays the closing owner."""
    return ctx.port(PortName.token_provider, credential=_credential(ctx))


def _adapter(ctx: BuildContext, settings: CopilotRuntimeSettings) -> ModelAdapter:
    config = settings.adapter_config()
    cloud = ctx.settings.cloud_profile.cloud.value
    platform = ctx.settings.platform.value
    hosts = parse_approved_hosts(settings.approved_hosts)
    try:
        require_endpoint(
            cloud, config.endpoint, kind=config.kind, platform=platform, approved_hosts=hosts
        )
    except CapabilityUnavailableError as exc:
        raise ComponentUnavailableError(_reason(exc.reason, "endpoint_refused")) from None
    region = settings.region or ""
    entries = resolve_adapters(
        cloud=cloud, region=region, configs=[config], platform=platform, approved_hosts=hosts
    )
    entry = next(e for e in entries if e.kind == settings.mode)
    if not entry.enabled:
        raise ComponentUnavailableError(_reason(entry.reason_code, "capability_unavailable"))
    try:
        # Bedrock signs with the platform's AWS credentials; the others send a bearer token.
        credential = (
            ctx.port(ApiPortName.credential) if settings.mode == "bedrock" else _token_provider(ctx)
        )
        return create_adapter(entry, cloud=cloud, credential=credential)
    except CapabilityUnavailableError as exc:
        raise ComponentUnavailableError(_reason(exc.reason, "capability_unavailable")) from None


def _conversation_store(ctx: BuildContext) -> ConversationStore:
    override = ctx.overrides.backend("copilot_conversation_store")
    if override is not None:
        if not isinstance(override, ConversationStore):
            raise ComponentUnavailableError("copilot_conversation_store_invalid")
        return override
    return ctx.port(ApiPortName.conversation_store)


def _date_clock(ctx: BuildContext) -> Callable[[], datetime] | None:
    clock = ctx.overrides.clock
    if clock is None:
        return None
    return lambda: datetime.fromtimestamp(clock(), UTC)


def _recorded_adapter(ctx: BuildContext) -> ModelAdapter:
    """The scripted demo adapter, only under ``NS_ENV=local`` (never hosted)."""
    if ctx.settings.env != "local":
        raise ComponentUnavailableError(MISCONFIGURED)
    return RecordedDemoAdapter(clock=_date_clock(ctx))


def _install(ctx: BuildContext, adapter: ModelAdapter) -> None:
    # The tool read ports (catalog, aggregates, recommendations) come from the data builder.
    catalog = ctx.shared(CATALOG_REPOSITORY)
    ctx.shared(AGGREGATE_READER)
    store = _conversation_store(ctx)
    state = ctx.app.state
    # Evidence resolves over the stores the data builder already published; an absent store just
    # omits its kind (see ``neurosphere_api.copilot.evidence``).
    evidence = StoreEvidenceReader(
        recommendations=getattr(state, "recommendation_store", None),
        evaluations=getattr(state, "evaluation_store", None),
        catalog=catalog,
    )
    configure_copilot(
        ctx.app,
        model_adapter=adapter,
        conversation_store=store,
        evidence_reader=evidence,
        clock=_date_clock(ctx),
        extra_ports=build_tool_ports(ctx),
        tool_auditor=CopilotToolAuditor.from_app_state(state),
    )
    try:
        get_copilot(_state_request(ctx))
    except DependencyTransientError:
        raise ComponentUnavailableError("copilot_unconfigured") from None


def _state_request(ctx: BuildContext) -> Request:
    """A request carrying only the app: what ``get_copilot`` resolves collaborators from."""
    return Request({"type": "http", "app": ctx.app, "headers": []})


def _environs(ctx: BuildContext) -> Iterable[Mapping[str, str]]:
    return (os.environ, ctx.environ)


def _runtime_settings(ctx: BuildContext) -> CopilotRuntimeSettings:
    """``NS_COPILOT_*``, overlaid with the stored ``copilot`` setting when one applies (PRP-45:
    stored fields are init arguments, so they beat env and the same validation runs)."""
    env = CopilotRuntimeSettings()
    snapshot = ctx.maybe_shared(STORED_SETTINGS)
    stored = None if snapshot is None else snapshot.setting("copilot")
    if stored is None:
        return env
    return CopilotRuntimeSettings(**copilot_init_args(stored, env_mode=env.mode))


def build(ctx: BuildContext) -> None:
    refuse_credential_shaped_env(*_environs(ctx))
    override = ctx.overrides.model_adapter
    if override is not None:  # tests only: a prebuilt adapter, never a live endpoint
        if not isinstance(override, ModelAdapter):
            ctx.failed("copilot", "model_adapter_invalid")
            return
        ctx.attempt("copilot", lambda: _install(ctx, override))
        return
    try:
        settings = _runtime_settings(ctx)
    except ValidationError:
        ctx.failed("copilot", MISCONFIGURED)
        return
    if settings.mode == "disabled":
        ctx.disabled("copilot")
        return
    if settings.mode == "recorded":
        ctx.attempt("copilot", lambda: _install(ctx, _recorded_adapter(ctx)))
        return
    ctx.attempt("copilot", lambda: _install(ctx, _adapter(ctx, settings)))


BUILDER: Final = BuilderSpec("copilot", COMPONENTS, build)
