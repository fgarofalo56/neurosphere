"""Vertex AI through its OpenAI-compatible endpoint (PRP-95 item 4).

A thin configuration of the ``openai_compatible`` adapter that keeps its own kind for gating and
reporting. ``endpoint`` is ``https://<host>/v1/projects/<project>/locations/<location>/endpoints/
openapi``, the model id is publisher-prefixed (``google/<model>``), and the default token scope
is ``cloud-platform``. What was verified and what was not is in
``docs/reference/model-providers.md``; UNVERIFIED there: ``finish_reason`` values, usage in the
stream and ``response_format``. An unknown finish reason is refused, missing usage stays unknown,
and the Vertex judge is not built (``judge_not_verified``).
"""

from __future__ import annotations

from typing import ClassVar

from neurosphere_core.copilot.models.endpoints import AdapterConfig, Cloud, token_scope
from neurosphere_core.copilot.models.protocol import AdapterKind

from neurosphere_adapters_models.openai_compatible import OpenAICompatibleAdapter

__all__ = ["JUDGE_REFUSAL", "VertexAdapter"]

JUDGE_REFUSAL = "judge_not_verified"


class VertexAdapter(OpenAICompatibleAdapter):
    kind: ClassVar[AdapterKind] = "vertex"

    def _scopes_for(self, config: AdapterConfig, cloud: Cloud) -> tuple[str, ...]:
        return (token_scope(config, cloud),)
