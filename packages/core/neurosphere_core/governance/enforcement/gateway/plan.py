"""The typed gateway enforcement plan (PRP-112 item 2).

A :class:`GatewayEnforcementPlan` is everything the APIM connector needs to render and apply a
``model_allow_list`` rule on one gateway, and nothing free-form: ids, names and bounded lists that
each match a fixed grammar. It never carries policy XML; the connector renders that from a
reviewed template (``gov-model-allow.xml``).

Stage ``apply`` writes the ``ns-gov-*`` fragment and includes it in the product policy of the
listed NeuroSphere-owned grant products; stage ``remove`` undoes what the listed gateway apply
records did. ``rollout`` ``canary`` targets exactly one product; ``all`` widens to every owned
product and needs an earlier verified apply of the same binding (``records`` non-empty).
"""

from __future__ import annotations

import re
from typing import Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

__all__ = [
    "APPLY_RECORD_PATTERN",
    "BINDING_ID_PATTERN",
    "DEPLOYMENT_NAME_PATTERN",
    "GATEWAY_ID_PATTERN",
    "MAX_ALLOWED",
    "MAX_PRODUCTS",
    "MAX_RECORDS",
    "MODEL_NAME_PATTERN",
    "AllowedModelRef",
    "GatewayEnforcementPlan",
    "OwnedProduct",
    "Rollout",
    "Stage",
]

#: Deterministic PRP-105 binding id (``b-`` + 32 hex).
BINDING_ID_PATTERN: Final = r"^b-[0-9a-f]{32}$"
GATEWAY_ID_PATTERN: Final = r"^gw-[0-9a-f]{32}$"
#: A deployment name as the gateway sees it (path parameter or body ``model``). No quote,
#: backslash, brace or whitespace can pass, so a name is safe inside a C# string literal.
DEPLOYMENT_NAME_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
MODEL_NAME_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
#: Apply record ids (the APIM connector mints ``apply-<hex>``).
APPLY_RECORD_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
_CANONICAL: Final = r"^(commercial|government):[^\s]{1,500}$"
_SLUG: Final = r"^[a-z0-9][a-z0-9._-]{0,63}$"
MAX_PRODUCTS: Final = 64
MAX_ALLOWED: Final = 64
MAX_RECORDS: Final = 32

Rollout = Literal["canary", "all"]
Stage = Literal["apply", "remove"]

_DEPLOYMENT: Final = re.compile(DEPLOYMENT_NAME_PATTERN)


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OwnedProduct(_Frozen):
    """A grant product NeuroSphere published on the gateway, and the apply record that proves it."""

    grant_id: str = Field(min_length=1, max_length=512, pattern=_CANONICAL)
    apply_record: str = Field(pattern=APPLY_RECORD_PATTERN)


class AllowedModelRef(_Frozen):
    """A model name and version from the rule; shown and audited, never sent to the gateway."""

    model_name: str = Field(pattern=MODEL_NAME_PATTERN)
    model_version: str | None = Field(default=None, pattern=MODEL_NAME_PATTERN)


class GatewayEnforcementPlan(_Frozen):
    """One stage of gateway enforcement for one binding on one gateway."""

    binding_id: str = Field(pattern=BINDING_ID_PATTERN)
    binding_target: str = Field(min_length=1, max_length=512, pattern=_CANONICAL)
    policy_id: str = Field(pattern=_SLUG)
    policy_version: int = Field(ge=1)
    gateway_id: str = Field(pattern=GATEWAY_ID_PATTERN)
    stage: Stage
    rollout: Rollout
    products: tuple[OwnedProduct, ...] = Field(default=(), max_length=MAX_PRODUCTS)
    allowed_models: tuple[AllowedModelRef, ...] = Field(default=(), max_length=MAX_ALLOWED)
    allowed_deployment_ids: tuple[str, ...] = Field(default=(), max_length=MAX_ALLOWED)
    allowed_deployments: tuple[str, ...] = Field(default=(), max_length=MAX_ALLOWED)
    records: tuple[str, ...] = Field(default=(), max_length=MAX_RECORDS)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        for name in self.allowed_deployments:
            if not _DEPLOYMENT.fullmatch(name):
                raise ValueError("invalid deployment name")
        for record in self.records:
            if not re.fullmatch(APPLY_RECORD_PATTERN, record):
                raise ValueError("invalid apply record id")
        grants = [p.grant_id for p in self.products]
        if len(set(grants)) != len(grants) or grants != sorted(grants):
            raise ValueError("products must be unique and sorted by grant id")
        if list(self.allowed_deployments) != sorted(set(self.allowed_deployments)):
            raise ValueError("allowed deployments must be unique and sorted")
        if len(set(self.records)) != len(self.records):
            raise ValueError("apply records must be unique")
        if self.stage == "apply":
            if not self.products:
                raise ValueError("an apply names at least one product")
            if not self.allowed_deployments:
                raise ValueError("an apply allows at least one deployment")
            if self.rollout == "canary" and len(self.products) != 1:
                raise ValueError("a canary targets exactly one product")
            if self.rollout == "all" and not self.records:
                raise ValueError("widening needs an earlier verified apply")
        elif not self.records:
            raise ValueError("a remove names the apply records it undoes")
        return self
