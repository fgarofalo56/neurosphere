"""Shared checks of the platform-control handlers (target ids, cloud, kind, tokens, checks)."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, Final

from neurosphere_contracts.actions.v1.target_ref import TargetRef

from neurosphere_core.actions.errors import TARGET_VERSION_CHANGED, ActionValidationError
from neurosphere_core.actions.platform_control.protocol import (
    ACTION_KIND_MISMATCH,
    CLOUD_BOUNDARY_MISMATCH,
    EFFECT_NEUROSPHERE_STATE,
    EVIDENCE_REQUIRED,
    INVALID_TARGET_ID,
    ROLLBACK_TOKEN_INVALID,
    ROLLBACK_TOKEN_MAX_CHARS,
    ROLLBACK_TOKEN_TOO_LARGE,
    ROLLBACK_UNAVAILABLE,
    TARGET_DOMAIN_MISMATCH,
    TARGET_NOT_FOUND,
    EvidenceValue,
    PlatformControlContext,
    PlatformControlRequest,
    ReadBackCheck,
)
from neurosphere_core.actions.platform_control.snapshots import (
    JSONValue,
    PriorStateStore,
    check_key,
    snapshot_key,
)
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    ForbiddenError,
    InternalError,
    InvalidSchemaError,
    NotFoundError,
    StaleVersionError,
    ValidationIssue,
)
from neurosphere_core.scope import IdentityScope

Clock = Callable[[], datetime]

NEUROSPHERE_SOURCE: Final = "neurosphere"
_CLOUDS: Final = frozenset({"commercial", "government"})
_UUID: Final = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_TOKEN_PREFIX: Final = "pc1:"  # noqa: S105 - a format prefix, not a credential


def utc_now() -> datetime:
    return datetime.now(UTC)


def timestamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_cloud(deployment_cloud: str) -> str:
    if deployment_cloud not in _CLOUDS:
        raise ValueError("deployment cloud must be commercial or government")
    return deployment_cloud


def require_kind(
    request: PlatformControlRequest, kinds: frozenset[str], entity_types: frozenset[str]
) -> None:
    """The kind and the target's entity type must belong to this handler."""
    if request.action_kind not in kinds or request.target.entity_type not in entity_types:
        raise ActionValidationError(
            ACTION_KIND_MISMATCH, "the target or diff belongs to another action kind"
        )


def require_cloud(canonical_id: str, deployment_cloud: str, scope: IdentityScope) -> str:
    """The target's cloud segment must be the deployment's (and the scope's) cloud."""
    cloud = canonical_id.split(":", 1)[0]
    if cloud != deployment_cloud or scope.cloud != deployment_cloud:
        raise ForbiddenError(
            "the target is in another cloud than this deployment", reason=CLOUD_BOUNDARY_MISMATCH
        )
    return cloud


def neurosphere_target_id(
    target: TargetRef, entity_type: str, deployment_cloud: str, scope: IdentityScope
) -> str:
    """``<cloud>:<customer>:neurosphere:<entity_type>:<id>`` -> ``<id>`` (cloud, customer checked).

    The cloud is checked first so a cross-cloud target is ``cloud_boundary_mismatch`` whatever
    else is wrong with it; another customer is ``not_found`` (scope-hiding).
    """
    require_cloud(target.canonical_id, deployment_cloud, scope)
    parts = target.canonical_id.split(":", 4)
    if (
        len(parts) != 5
        or parts[2] != NEUROSPHERE_SOURCE
        or parts[3] != entity_type
        or target.entity_type != entity_type
    ):
        raise ActionValidationError(INVALID_TARGET_ID, "not a NeuroSphere target of this kind")
    if parts[1] != scope.customer_id:
        raise not_found()
    return parts[4]


def not_found() -> NotFoundError:
    return NotFoundError("no such target in scope", reason=TARGET_NOT_FOUND)


def target_domain_mismatch() -> ForbiddenError:
    return ForbiddenError(
        "the target lives in another domain than the intent", reason=TARGET_DOMAIN_MISMATCH
    )


def require_intent_domain(ctx: PlatformControlContext, domain_id: str) -> None:
    """A rollback writes only in the executed intent's domain, however wide the scope is."""
    if ctx.domain_id is not None and domain_id != ctx.domain_id:
        raise target_domain_mismatch()


def stale(detail: str = "the target changed since the intent was confirmed") -> StaleVersionError:
    return StaleVersionError(detail, reason=TARGET_VERSION_CHANGED)


def require_evidence(ctx: PlatformControlContext) -> tuple[str, str]:
    """The executed intent's id and the approving audit id (lowercase UUIDs)."""
    intent_id, audit_id = ctx.intent_id, ctx.audit_id
    if (
        intent_id is None
        or audit_id is None
        or not _UUID.fullmatch(intent_id)
        or not _UUID.fullmatch(audit_id)
    ):
        raise InvalidSchemaError(
            "applying needs the executed intent id and the approving audit id",
            errors=[ValidationIssue("/intent_id", "required")],
            reason=EVIDENCE_REQUIRED,
        )
    return intent_id, audit_id


def principal_id(scope: IdentityScope) -> str:
    principal = scope.to_contract().principal.principal_id
    return str(getattr(principal, "root", principal))


def evidence(request: PlatformControlRequest, **extra: EvidenceValue) -> dict[str, EvidenceValue]:
    """The common evidence block: effect, kind and target; ids and versions only."""
    out: dict[str, EvidenceValue] = {
        "effect": EFFECT_NEUROSPHERE_STATE,
        "action_kind": request.action_kind,
        "entity_type": request.target.entity_type,
        "target_id": request.target.canonical_id,
    }
    out.update(extra)
    return out


def strict_equal(a: Any, b: Any) -> bool:
    """Type-strict equality (``True`` is not ``1``), recursive over JSON containers."""
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return a.keys() == b.keys() and all(strict_equal(a[k], b[k]) for k in a)
    if isinstance(a, list | tuple) and isinstance(b, list | tuple):
        return len(a) == len(b) and all(strict_equal(x, y) for x, y in zip(a, b, strict=True))
    if type(a) is not type(b):
        return False
    return bool(a == b)


def check(op: str, path: str, expected: Any, observed: Any) -> ReadBackCheck:
    return ReadBackCheck(
        op=op,
        path=path,
        expected=expected,
        observed=observed,
        matched=strict_equal(expected, observed),
    )


def encode_token(kind: str, payload: Mapping[str, Any]) -> str:
    """``pc1:`` + compact JSON naming the kind; ids, versions and a snapshot key only.

    A token longer than :data:`ROLLBACK_TOKEN_MAX_CHARS` is refused here (``internal_error``
    reason ``rollback_token_too_large``): the executor could not persist it. Some handlers only
    reach this after their write, so every handler keeps its token bounded by construction (the
    prior record goes to a :class:`PriorStateStore`, never into the token).
    """
    token = _TOKEN_PREFIX + json.dumps(
        {"kind": kind, **payload}, separators=(",", ":"), sort_keys=True
    )
    if len(token) > ROLLBACK_TOKEN_MAX_CHARS:
        raise InternalError(
            "the rollback token is longer than the executor can keep",
            reason=ROLLBACK_TOKEN_TOO_LARGE,
        )
    return token


def digest_of(value: str) -> str:
    """``sha256:<hex>`` of a string of unbounded length (an ETag in a token)."""
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


async def record_prior_state(
    store: PriorStateStore,
    ctx: PlatformControlContext,
    kind: str,
    intent_id: str,
    payload: Mapping[str, JSONValue],
) -> str:
    """Write the prior-state snapshot BEFORE the store write; returns its key for the token."""
    key = snapshot_key(kind, intent_id)
    await store.put(ctx.scope.customer_id, key, payload)
    return key


async def load_prior_state(
    store: PriorStateStore,
    ctx: PlatformControlContext,
    body: Mapping[str, Any],
    target_id: str,
) -> Mapping[str, Any]:
    """The snapshot the token names; ``rollback_unavailable`` when it is missing.

    The key must belong to the token's kind and the snapshot must name the same target,
    otherwise the token is ``rollback_token_invalid``.
    """
    key = token_field(body, "snapshot_key", str)
    if not key.startswith(f"{body.get('kind')}:"):
        raise InvalidSchemaError("the rollback token is not usable", reason=ROLLBACK_TOKEN_INVALID)
    try:
        check_key(key)
    except InvalidSchemaError:
        raise InvalidSchemaError(
            "the rollback token is not usable", reason=ROLLBACK_TOKEN_INVALID
        ) from None
    snapshot = await store.get(ctx.scope.customer_id, key)
    if snapshot is None:
        raise CapabilityUnavailableError(
            ROLLBACK_UNAVAILABLE, "the prior state of this change was not recorded"
        )
    if snapshot.get("target_id") != target_id:
        raise InvalidSchemaError("the token names another target", reason=ROLLBACK_TOKEN_INVALID)
    return snapshot


def decode_token(token: str, kinds: frozenset[str]) -> dict[str, Any]:
    if not isinstance(token, str) or not token.startswith(_TOKEN_PREFIX):
        raise InvalidSchemaError("the rollback token is not usable", reason=ROLLBACK_TOKEN_INVALID)
    try:
        body = json.loads(token[len(_TOKEN_PREFIX) :])
    except ValueError:
        raise InvalidSchemaError(
            "the rollback token is not usable", reason=ROLLBACK_TOKEN_INVALID
        ) from None
    if not isinstance(body, dict):
        raise InvalidSchemaError("the rollback token is not usable", reason=ROLLBACK_TOKEN_INVALID)
    if body.get("kind") not in kinds:
        raise ActionValidationError(ACTION_KIND_MISMATCH, "the token belongs to another kind")
    return body


def token_field(body: Mapping[str, Any], name: str, kind: type | tuple[type, ...]) -> Any:
    value = body.get(name)
    if not isinstance(value, kind) or (isinstance(value, bool) and kind is int):
        raise InvalidSchemaError("the rollback token is not usable", reason=ROLLBACK_TOKEN_INVALID)
    return value
