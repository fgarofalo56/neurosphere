"""Entry-point registration for the models adapters.

The entry point registers the model factories with the core gating module, which looks them up
by adapter kind. No ``PortName`` backend is registered: nothing asks the registry for
``model_adapter`` or ``judge``. Importing this module loads no vendor SDK.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from neurosphere_core.copilot.models.protocol import ModelAdapter
    from neurosphere_core.evaluation.judge import Judge
    from neurosphere_core.platform.registry import BackendRegistry

__all__ = ["register"]


def _compatible_adapter(kind: str, config: Any, **kwargs: Any) -> ModelAdapter:
    from neurosphere_core.errors import CapabilityUnavailableError

    from neurosphere_adapters_models.openai_compatible import OpenAICompatibleAdapter
    from neurosphere_adapters_models.vertex import VertexAdapter

    kwargs.pop("client", None)
    if kwargs.get("credential") is None:
        raise CapabilityUnavailableError("credential_required", "a token provider is required")
    adapter = VertexAdapter if kind == "vertex" else OpenAICompatibleAdapter
    return adapter(config, **kwargs)


def _openai_adapter(config: Any, **kwargs: Any) -> ModelAdapter:
    return _compatible_adapter("openai_compatible", config, **kwargs)


def _vertex_adapter(config: Any, **kwargs: Any) -> ModelAdapter:
    return _compatible_adapter("vertex", config, **kwargs)


def _openai_judge(config: Any, **kwargs: Any) -> Judge:
    from neurosphere_core.errors import CapabilityUnavailableError
    from neurosphere_core.evaluation.endpoint_judge import EndpointJudge

    kwargs.pop("client", None)
    if kwargs.get("credential") is None:
        raise CapabilityUnavailableError("credential_required", "a token provider is required")
    return EndpointJudge(config, **kwargs)


def _bedrock_adapter(config: Any, **kwargs: Any) -> ModelAdapter:
    from neurosphere_adapters_models.bedrock import BedrockAdapter

    kwargs.pop("transport", None)  # boto3, not httpx
    return BedrockAdapter(config, **kwargs)


def _bedrock_judge(config: Any, **kwargs: Any) -> Judge:
    from neurosphere_adapters_models.bedrock import BedrockJudge

    kwargs.pop("transport", None)
    return BedrockJudge(config, **kwargs)


def register(registry: BackendRegistry) -> None:
    """Register the three portable model kinds."""
    from neurosphere_core.copilot.models.gating import ModelFactories, register_model_factories

    from neurosphere_adapters_models.vertex import JUDGE_REFUSAL

    register_model_factories("openai_compatible", ModelFactories(_openai_adapter, _openai_judge))
    register_model_factories("bedrock", ModelFactories(_bedrock_adapter, _bedrock_judge))
    register_model_factories("vertex", ModelFactories(_vertex_adapter, judge_refusal=JUDGE_REFUSAL))
