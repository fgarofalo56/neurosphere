"""The Azure provider for the core ports (PRP-87 item 3). An adapter path: it may import Azure.

``neurosphere_core.platform`` and ``neurosphere_core.platform.ports`` never import this package.
"""

from __future__ import annotations

from neurosphere_core.platform.azure.registration import AzureBackendContext, register
from neurosphere_core.platform.azure.tokens import AzureTokenProvider

__all__ = ["AzureBackendContext", "AzureTokenProvider", "register"]
