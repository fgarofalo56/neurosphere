"""Model-client ports (copilot adapter, evaluation judge): designated in place.

``ModelAdapter`` resolves lazily (its module imports an Azure SDK, see ``_lazy``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from neurosphere_core.evaluation.judge import Judge
from neurosphere_core.platform.ports._lazy import lazy_getattr

if TYPE_CHECKING:
    from neurosphere_core.copilot.models.protocol import ModelAdapter

LAZY: dict[str, str] = {"ModelAdapter": "neurosphere_core.copilot.models.protocol"}

__getattr__ = lazy_getattr(__name__, LAZY)

__all__ = ["Judge", "ModelAdapter"]
