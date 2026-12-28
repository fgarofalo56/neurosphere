"""Adapter availability from the capability matrix: disabled-with-reason, never dropped.

``resolve_adapters`` always returns one :class:`AdapterAvailability` per adapter kind. An
adapter is enabled only when its configuration is present, its endpoint belongs to the
deployment's cloud, and every capability it needs resolves ``supported`` in the matrix for the
deployment's cloud and region (only same-cloud rows are ever consulted, so a Government
deployment cannot be satisfied by a Commercial row).

* ``approved_endpoint`` needs ``foundry.<model_feature>`` (with ``sku``).
* ``foundry_agent`` needs ``foundry.base``, ``foundry.agent_function_calling`` and the model.
* ``fixture`` is synthetic and always enabled.
* ``openai_compatible``, ``bedrock`` and ``vertex`` need ``openai_compatible.<model_feature>``,
  ``bedrock.<model_feature>`` or ``vertex_ai.<model_feature>`` on the deployment's own
  ``platform``; an Azure row never satisfies them. The shipped matrix has no such rows, so they
  resolve ``not_verified`` until a cited row is added. They are built by factories that
  ``neurosphere_adapters_models`` registers: core never imports that package.

``create_adapter`` refuses a disabled entry with ``capability_unavailable``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from neurosphere_core.capabilities import (
    CapabilityMatrix,
    CapabilityResult,
    DeploymentProfile,
    FeatureRequest,
    validate_profile,
)
from neurosphere_core.copilot.models.approved_endpoint import ApprovedEndpointAdapter
from neurosphere_core.copilot.models.endpoints import AdapterConfig, Cloud, endpoint_problem
from neurosphere_core.copilot.models.foundry_agent import FoundryAgentAdapter
from neurosphere_core.copilot.models.protocol import (
    ADAPTER_KINDS,
    AZURE_ADAPTER_KINDS,
    PORTABLE_ADAPTER_KINDS,
    AdapterKind,
    ModelAdapter,
)
from neurosphere_core.copilot.models.recorded import FixtureAdapter
from neurosphere_core.copilot.models.rest import TokenSource
from neurosphere_core.errors import CapabilityUnavailableError
from neurosphere_core.evaluation.judge import Judge
from neurosphere_core.platform.registry import BackendRegistry

_FOUNDRY = "foundry"
#: Matrix service of each portable kind.
_PORTABLE_SERVICES: Final[dict[AdapterKind, str]] = {
    "openai_compatible": "openai_compatible",
    "bedrock": "bedrock",
    "vertex": "vertex_ai",
}


@dataclass(frozen=True)
class ModelFactories:
    """Builders for one portable kind.

    Each is called as ``build(config, cloud=, platform=, approved_hosts=, credential=,
    transport=, client=)``. ``judge`` is ``None`` when the judge is not built for the kind, and
    ``judge_refusal`` then carries the reason code.
    """

    adapter: Callable[..., ModelAdapter]
    judge: Callable[..., Judge] | None = None
    judge_refusal: str = "judge_not_built"


_REGISTERED: dict[AdapterKind, ModelFactories] = {}


def register_model_factories(kind: AdapterKind, factories: ModelFactories) -> None:
    """Called by the adapters package's entry point; registering twice replaces."""
    if kind not in PORTABLE_ADAPTER_KINDS:
        raise ValueError(f"{kind} is not a portable adapter kind")
    _REGISTERED[kind] = factories


def _factories(kind: AdapterKind) -> ModelFactories:
    if kind not in _REGISTERED:
        BackendRegistry().load_entry_points()  # each entry point registers its factories
    if kind not in _REGISTERED:
        raise CapabilityUnavailableError(
            "adapter_not_installed", f"no installed package provides the {kind} adapter"
        )
    return _REGISTERED[kind]


class AdapterAvailability(BaseModel):
    """Whether one adapter may be used, and why not when it may not."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: AdapterKind
    enabled: bool
    reason_code: str | None = None
    reason: str | None = None
    config: AdapterConfig | None = None
    capabilities: tuple[CapabilityResult, ...] = ()
    platform: str = "azure"
    approved_hosts: tuple[str, ...] = ()


def _requests(config: AdapterConfig) -> tuple[FeatureRequest, ...]:
    requests: list[FeatureRequest] = []
    service = _PORTABLE_SERVICES.get(config.kind, _FOUNDRY)
    if config.kind == "foundry_agent":
        requests.append(FeatureRequest(service=_FOUNDRY, feature="base"))
        requests.append(FeatureRequest(service=_FOUNDRY, feature="agent_function_calling"))
    if config.model_feature:
        requests.append(
            FeatureRequest(service=service, feature=config.model_feature, sku=config.sku)
        )
    return tuple(requests)


def _disabled(
    kind: AdapterKind,
    code: str,
    reason: str,
    config: AdapterConfig | None = None,
    capabilities: tuple[CapabilityResult, ...] = (),
) -> AdapterAvailability:
    return AdapterAvailability(
        kind=kind,
        enabled=False,
        reason_code=code,
        reason=reason,
        config=config,
        capabilities=capabilities,
    )


def _evaluate(
    config: AdapterConfig,
    cloud: Cloud,
    region: str,
    matrix: CapabilityMatrix | None,
    today: date | None,
    allow_preview: bool,
    platform: str,
    approved_hosts: tuple[str, ...],
) -> AdapterAvailability:
    problem = endpoint_problem(
        cloud,
        config.endpoint,
        kind=config.kind,
        platform=platform,
        approved_hosts=approved_hosts,
    )
    if problem is not None:
        return _disabled(config.kind, problem[0], problem[1], config)
    if config.kind in PORTABLE_ADAPTER_KINDS and not config.model_id:
        return _disabled(config.kind, "model_id_missing", "no model id is configured", config)
    if not config.model_feature:
        return _disabled(
            config.kind,
            "model_feature_missing",
            "no capability-matrix model feature is configured, so availability is unverified",
            config,
        )
    try:
        profile = DeploymentProfile(
            cloud=cloud,
            regions=(region,),
            hosting="aks",
            analytics="fabric",
            features=_requests(config),
            allow_preview=allow_preview,
            platform=platform,  # type: ignore[arg-type]  # validated by the model
        )
    except ValidationError:
        # An empty, malformed or non-deployable region (for example usdod*, #212).
        return _disabled(
            config.kind,
            "capability_unavailable",
            f"region {region!r} is not a deployable {cloud} region",
            config,
        )
    result = validate_profile(profile, matrix, today)
    capabilities = tuple(r for r in result.results if r.kind == "feature")
    blocked = [r for r in capabilities if r.status == "disabled"]
    if blocked:
        first = blocked[0]
        return _disabled(
            config.kind,
            first.reason_code or "capability_unavailable",
            "; ".join(r.reason or r.capability for r in blocked),
            config,
            capabilities,
        )
    if config.kind == "bedrock" and config.region is None:
        config = config.model_copy(update={"region": region})  # the SigV4 signing region
    return AdapterAvailability(
        kind=config.kind,
        enabled=True,
        config=config,
        capabilities=capabilities,
        platform=platform,
        approved_hosts=approved_hosts,
    )


def resolve_adapters(
    *,
    cloud: Cloud,
    region: str,
    configs: Sequence[AdapterConfig],
    matrix: CapabilityMatrix | None = None,
    today: date | None = None,
    allow_preview: bool = False,
    platform: str = "azure",
    approved_hosts: Sequence[str] = (),
) -> tuple[AdapterAvailability, ...]:
    """One availability entry per adapter kind, in ``ADAPTER_KINDS`` order.

    On ``platform="azure"`` with no portable kind configured only the Azure kinds are reported.
    """
    by_kind: dict[AdapterKind, AdapterConfig] = {}
    for config in configs:
        if config.kind in by_kind:
            raise ValueError(f"duplicate adapter config for kind {config.kind!r}")
        by_kind[config.kind] = config
    out: list[AdapterAvailability] = []
    hosts = tuple(approved_hosts)
    portable = platform != "azure" or any(k in PORTABLE_ADAPTER_KINDS for k in by_kind)
    for kind in ADAPTER_KINDS if portable else AZURE_ADAPTER_KINDS:
        if kind == "fixture":
            out.append(AdapterAvailability(kind=kind, enabled=True, config=by_kind.get(kind)))
        elif kind not in by_kind:
            out.append(_disabled(kind, "not_configured", f"{kind} is not configured"))
        else:
            out.append(
                _evaluate(
                    by_kind[kind], cloud, region, matrix, today, allow_preview, platform, hosts
                )
            )
    return tuple(out)


def create_adapter(
    availability: AdapterAvailability,
    *,
    cloud: Cloud,
    credential: TokenSource | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    scenario: str | None = None,
    client: object | None = None,
) -> ModelAdapter:
    """Build the adapter for an enabled entry; a disabled one raises ``capability_unavailable``.

    ``credential`` is a managed-identity ``TokenSource`` (required for the REST
    adapters; for ``bedrock`` it is the platform's AWS credentials object). ``client`` is an
    injected provider client (``bedrock`` tests). ``scenario`` selects the recorded conversation
    for the fixture adapter.
    """
    if not availability.enabled:
        raise CapabilityUnavailableError(
            availability.reason_code or "capability_unavailable", availability.reason
        )
    if availability.kind == "fixture":
        return FixtureAdapter(scenario or "text_answer")
    if availability.kind in PORTABLE_ADAPTER_KINDS and availability.config is not None:
        return _factories(availability.kind).adapter(
            availability.config,
            cloud=cloud,
            platform=availability.platform,
            approved_hosts=availability.approved_hosts,
            credential=credential,
            transport=transport,
            client=client,
        )
    if availability.config is None or credential is None:
        raise CapabilityUnavailableError(
            "credential_required", "a managed-identity credential is required"
        )
    if availability.kind == "approved_endpoint":
        return ApprovedEndpointAdapter(
            availability.config, cloud=cloud, credential=credential, transport=transport
        )
    # FoundryAgentAdapter is typed to the Azure credential (not owned here); it only calls
    # get_token(scope).token, which any TokenSource provides.
    return FoundryAgentAdapter(
        availability.config,
        cloud=cloud,
        credential=credential,  # type: ignore[arg-type]
        transport=transport,
    )


def create_judge(
    availability: AdapterAvailability,
    *,
    cloud: Cloud,
    credential: object | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    client: object | None = None,
) -> Judge:
    """The judge of an enabled portable entry. Azure judges are built by their callers."""
    if not availability.enabled or availability.config is None:
        raise CapabilityUnavailableError(
            availability.reason_code or "capability_unavailable", availability.reason
        )
    factories = _factories(availability.kind)
    if factories.judge is None:
        raise CapabilityUnavailableError(
            factories.judge_refusal, f"the {availability.kind} judge is not built"
        )
    return factories.judge(
        availability.config,
        cloud=cloud,
        platform=availability.platform,
        approved_hosts=availability.approved_hosts,
        credential=credential,
        transport=transport,
        client=client,
    )
