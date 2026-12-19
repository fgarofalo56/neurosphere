"""Per-cloud hosts and token scopes (docs/connectors/verification/entra-identity.md).

Graph service roots from https://learn.microsoft.com/graph/deployments (retrieved 2026-12-18);
ARM hosts from the Azure Government developer guidance and ``neurosphere_core.cloud.profile``.
A Government run only ever builds Government URLs: nothing here falls back to Commercial.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

__all__ = ["ALL_HOSTS", "ALL_TOKEN_SCOPES", "CLOUD_HOSTS", "CloudHosts", "cloud_of"]

Cloud = Literal["commercial", "government"]


@dataclass(frozen=True, slots=True)
class CloudHosts:
    graph: str
    arm: str

    @property
    def graph_scope(self) -> str:
        return f"https://{self.graph}/.default"

    @property
    def arm_scope(self) -> str:
        return f"https://{self.arm}/.default"


CLOUD_HOSTS: Final[dict[Cloud, CloudHosts]] = {
    "commercial": CloudHosts(graph="graph.microsoft.com", arm="management.azure.com"),
    # US Gov L4 (GCC High). L5 (DoD) is not built (verification file).
    "government": CloudHosts(graph="graph.microsoft.us", arm="management.usgovcloudapi.net"),
}
ALL_HOSTS: Final = tuple(h for c in CLOUD_HOSTS.values() for h in (c.graph, c.arm))
ALL_TOKEN_SCOPES: Final = tuple(
    s for c in CLOUD_HOSTS.values() for s in (c.graph_scope, c.arm_scope)
)


def cloud_of(domain_id: str) -> Cloud | None:
    """The cloud segment of a canonical domain id (the runner checked it against the
    deployment's cloud before the run); None when it is neither cloud."""
    head = domain_id.split(":", 1)[0]
    if head == "commercial":
        return "commercial"
    if head == "government":
        return "government"
    return None
