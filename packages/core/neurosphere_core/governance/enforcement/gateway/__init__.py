"""Gateway enforcement point (PRP-112): compile ``model_allow_list`` for the APIM gateway.

:func:`compile_binding` turns a published policy and a ``gateway`` binding into a typed
:class:`GatewayEnforcementPlan`; :func:`apply_diff` / :func:`parse_apply_diff` are the
``gateway_policy_apply`` diff grammar. The APIM connector renders and applies the plan; this
package does no I/O.
"""

from neurosphere_core.governance.enforcement.gateway.compile import (
    ALLOW_LIST_EMPTY,
    BINDING_NOT_ENFORCE,
    BINDING_NOT_GATEWAY,
    BINDING_STILL_ENFORCED,
    CANARY_REQUIRED,
    DEPLOYMENT_NAME_INVALID,
    DEPLOYMENT_OUT_OF_SCOPE,
    GATEWAY_TARGET_REQUIRED,
    GOVERNMENT_AUDIT_ONLY,
    MODEL_ALLOW_LIST,
    NO_OWNED_PRODUCTS,
    POLICY_MISMATCH,
    POLICY_NOT_PUBLISHED,
    RULE_KIND_NOT_GATEWAY,
    compile_binding,
    deployment_name,
    gateway_of_binding,
)
from neurosphere_core.governance.enforcement.gateway.diff import (
    BAD_GATEWAY_ENFORCEMENT_DIFF,
    GATEWAY_ENFORCEMENT_PATH,
    GATEWAY_POLICY_APPLY_KIND,
    VERSION_GOV_ABSENT,
    VERSION_GOV_PRESENT,
    apply_diff,
    parse_apply_diff,
    parse_apply_operations,
)
from neurosphere_core.governance.enforcement.gateway.plan import (
    DEPLOYMENT_NAME_PATTERN,
    MAX_ALLOWED,
    MAX_PRODUCTS,
    MAX_RECORDS,
    AllowedModelRef,
    GatewayEnforcementPlan,
    OwnedProduct,
    Rollout,
    Stage,
)

__all__ = [
    "ALLOW_LIST_EMPTY",
    "BAD_GATEWAY_ENFORCEMENT_DIFF",
    "BINDING_NOT_ENFORCE",
    "BINDING_NOT_GATEWAY",
    "BINDING_STILL_ENFORCED",
    "CANARY_REQUIRED",
    "DEPLOYMENT_NAME_INVALID",
    "DEPLOYMENT_NAME_PATTERN",
    "DEPLOYMENT_OUT_OF_SCOPE",
    "GATEWAY_ENFORCEMENT_PATH",
    "GATEWAY_POLICY_APPLY_KIND",
    "GATEWAY_TARGET_REQUIRED",
    "GOVERNMENT_AUDIT_ONLY",
    "MAX_ALLOWED",
    "MAX_PRODUCTS",
    "MAX_RECORDS",
    "MODEL_ALLOW_LIST",
    "NO_OWNED_PRODUCTS",
    "POLICY_MISMATCH",
    "POLICY_NOT_PUBLISHED",
    "RULE_KIND_NOT_GATEWAY",
    "VERSION_GOV_ABSENT",
    "VERSION_GOV_PRESENT",
    "AllowedModelRef",
    "GatewayEnforcementPlan",
    "OwnedProduct",
    "Rollout",
    "Stage",
    "apply_diff",
    "compile_binding",
    "deployment_name",
    "gateway_of_binding",
    "parse_apply_diff",
    "parse_apply_operations",
]
