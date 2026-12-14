"""Tenancy guard shared by every runner-built sink (PRP-117).

Every entity, edge and domain a connector touches must belong to the config's customer, cloud and
``domain_ids``. A refusal is ``forbidden`` with reason ``connector_tenancy_refused`` and a fixed
message: the offending id is never echoed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from neurosphere_core.errors import ForbiddenError

__all__ = ["TENANCY_REFUSED", "TenancyGuard"]

TENANCY_REFUSED: Final = "connector_tenancy_refused"


def _refused() -> ForbiddenError:
    return ForbiddenError("the connector may not touch this resource", reason=TENANCY_REFUSED)


@dataclass(frozen=True)
class TenancyGuard:
    customer_id: str
    cloud: str
    connector_id: str
    domain_ids: tuple[str, ...]

    @classmethod
    def of(
        cls, *, customer_id: str, cloud: str, connector_id: str, domain_ids: Sequence[str]
    ) -> TenancyGuard:
        return cls(customer_id, cloud, connector_id, tuple(domain_ids))

    def check_canonical_id(self, canonical_id: str) -> None:
        """``<cloud>:<customer>:<source>:<type>:<id>`` of this cloud and customer."""
        parts = canonical_id.split(":", 4)
        if len(parts) != 5 or parts[0] != self.cloud or parts[1] != self.customer_id:
            raise _refused()

    def check_domain(self, domain_id: str) -> None:
        if domain_id not in self.domain_ids:
            raise _refused()

    def check_customer_cloud(self, customer_id: str, cloud: str) -> None:
        if customer_id != self.customer_id or cloud != self.cloud:
            raise _refused()

    def check_connector(self, connector_id: str) -> None:
        if connector_id != self.connector_id:
            raise _refused()
