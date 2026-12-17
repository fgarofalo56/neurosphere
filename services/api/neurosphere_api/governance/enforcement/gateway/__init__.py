"""Gateway enforcement routes (PRP-112): ``gateway_policy_apply`` drafts, record and check."""

from neurosphere_api.governance.enforcement.gateway.router import PREFIX, build_router, register

__all__ = ["PREFIX", "build_router", "register"]
