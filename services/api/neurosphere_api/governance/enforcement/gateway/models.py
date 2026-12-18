"""Request and response bodies of the gateway enforcement routes (PRP-112 item 5).

Identity, target, version and the diff are server-side: a caller names a binding, a rollout and
(for a binding without a target) the registered gateway; nothing else reaches the plan.
"""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from neurosphere_api.governance.policy.models import PointCapabilityView

__all__ = [
    "BindingApplyBody",
    "BindingCheckBody",
    "BindingCheckView",
    "BindingRecordBody",
    "BindingRemoveBody",
    "EnforcementBindingList",
    "EnforcementBindingView",
    "GatewayChoiceView",
]

_GATEWAY_ID = r"^gw-[0-9a-f]{32}$"
_IDEMPOTENCY = r"^[A-Za-z0-9._:-]{16,128}$"
_UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

Channel = Literal["button", "chat", "rest", "mcp"]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BindingApplyBody(_Body):
    """``POST .../apply``: ``canary`` (one product) first, then ``all``, each its own intent."""

    rollout: Literal["canary", "all"] = "canary"
    gateway_id: Annotated[str, Field(pattern=_GATEWAY_ID)] | None = None
    idempotency_key: Annotated[str, Field(pattern=_IDEMPOTENCY)]
    channel: Channel = "rest"


class BindingRemoveBody(_Body):
    """``POST .../remove``: undo every verified apply on the gateway (binding back in audit/off)."""

    gateway_id: Annotated[str, Field(pattern=_GATEWAY_ID)] | None = None
    idempotency_key: Annotated[str, Field(pattern=_IDEMPOTENCY)]
    channel: Channel = "rest"


class BindingRecordBody(_Body):
    """``POST .../record``: the executed ``gateway_policy_apply`` intent to record."""

    intent_id: Annotated[str, Field(pattern=_UUID)]


class BindingCheckBody(_Body):
    """``POST .../check``: dry-run the last recorded apply against the gateway (never applies)."""


class GatewayChoiceView(BaseModel):
    """A gateway registered in the binding's domain, for a binding without a target."""

    gateway_id: str
    name: str
    cloud: Literal["commercial", "government"]
    mode: Literal["observe", "manage"]


class EnforcementBindingView(BaseModel):
    """One binding with what its point can block and, for the gateway, why it cannot act.

    ``advisory`` is set when nothing can be written: "Government: audit only, the gateway cannot
    be managed in this cloud" or "gateway in observe mode" (the target gateway). ``note`` states
    how far the control is verified.
    """

    binding: dict[str, Any]
    etag: str
    version: int
    retired: bool
    capability: PointCapabilityView | None = None
    gateway_id: str | None = None
    gateways: list[GatewayChoiceView] = Field(default_factory=list)
    advisory: str | None = None
    note: str | None = None


class EnforcementBindingList(BaseModel):
    items: list[EnforcementBindingView]


class BindingCheckView(BaseModel):
    """``POST .../check``: whether the gateway still holds the recorded plan."""

    binding: EnforcementBindingView
    drifted: bool
    reason: str | None = None
