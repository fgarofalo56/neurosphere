"""Access-token validation for one generic OIDC issuer (PRP-93), beside the Entra validator.

Same contract as ``JwtValidator``: a bearer token in, ``VerifiedClaims`` out, or ``unauthorized``
(401) with a reason code; a key set that cannot be established is ``dependency_transient``. No
log line, message or error body carries a token, a claim value or a configured value.

Order of checks: size and shape, header ``alg`` allowlist (RS256), ``kid`` lookup in the pinned
JWKS (header members such as ``jku``, ``x5u`` and ``jwk`` are never read), signature, exact
issuer, audience or client id, tenant claim, required exact-value claims, lifetime, then the
claim map. A claim that is missing, of another shape or ambiguous denies the token.
"""

from __future__ import annotations

import math
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Final, Literal

import jwt
from pydantic import ValidationError

from neurosphere_core.auth.jwt.claims import MAX_LIST_CLAIM_ITEMS, VerifiedClaims
from neurosphere_core.auth.jwt.config import ALLOWED_ALGORITHMS
from neurosphere_core.auth.jwt.jwks import (
    DEFAULT_CACHE_TTL_SECONDS,
    DEFAULT_MIN_REFRESH_INTERVAL_SECONDS,
    MAX_KID_LENGTH,
    AsyncHttpClient,
    Clock,
    HttpJwksFetcher,
    JwksCache,
    SigningKey,
)
from neurosphere_core.auth.jwt.validator import extract_bearer_token
from neurosphere_core.auth.oidc.config import ClaimPath, OidcIssuerConfig
from neurosphere_core.errors import InvalidSchemaError, UnauthorizedError

__all__ = ["OidcValidator", "create_oidc_validator"]

_DETAIL: Final = "invalid bearer token"
_MISSING: Final = object()
_MAX_SUBJECT_LENGTH: Final = 128


def _reject(reason: str) -> UnauthorizedError:
    return UnauthorizedError(_DETAIL, reason=reason)


class OidcValidator:
    """Validates access tokens of exactly one configured issuer (``OidcIssuerConfig``)."""

    def __init__(
        self, config: OidcIssuerConfig, jwks: JwksCache, *, clock: Clock = time.time
    ) -> None:
        if jwks.source_url != config.jwks_uri:
            raise InvalidSchemaError(
                "JWKS source does not match the configured issuer", reason="config"
            )
        self._config = config
        self._jwks = jwks
        self._clock = clock

    @property
    def config(self) -> OidcIssuerConfig:
        return self._config

    async def authenticate(self, authorization: str | None) -> VerifiedClaims:
        """Extract the bearer token from an ``Authorization`` header value and validate it."""
        return await self._validate(extract_bearer_token(authorization))

    async def validate(self, token: str | None) -> VerifiedClaims:
        # The one size and shape check lives in the header path; a bare token goes through it.
        return await self._validate(extract_bearer_token(f"Bearer {token or ''}"))

    async def _validate(self, token: str) -> VerifiedClaims:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise _reject("malformed_token") from None
        alg = header.get("alg")
        if not isinstance(alg, str) or alg not in ALLOWED_ALGORITHMS:
            raise _reject("disallowed_algorithm")
        kid = header.get("kid")
        if not isinstance(kid, str) or not 0 < len(kid) <= MAX_KID_LENGTH:
            raise _reject("missing_kid")
        key = await self._jwks.get_key(kid)
        if key.algorithm != alg:
            raise _reject("disallowed_algorithm")
        payload = self._verify_signature(token, key)
        self._check_issuer(payload)
        audience = self._audience(payload)
        self._check_tenant(payload)
        self._check_required(payload)
        return self._claims(payload, audience)

    def _verify_signature(self, token: str, key: SigningKey) -> dict[str, Any]:
        # Registered claims are checked below, each with its own reason and the injected clock.
        try:
            return jwt.decode(
                token,
                key.key,
                algorithms=[key.algorithm],
                options={
                    "verify_signature": True,
                    "verify_aud": False,
                    "verify_iss": False,
                    "verify_exp": False,
                    "verify_nbf": False,
                    "verify_iat": False,
                    "verify_sub": False,
                    "verify_jti": False,
                },
            )
        except jwt.InvalidSignatureError:
            raise _reject("invalid_signature") from None
        except jwt.InvalidAlgorithmError:
            raise _reject("disallowed_algorithm") from None
        except jwt.PyJWTError:
            raise _reject("malformed_token") from None

    def _check_issuer(self, payload: Mapping[str, Any]) -> None:
        if payload.get("iss") is None:
            raise _reject("missing_claim")
        if payload["iss"] != self._config.issuer:
            raise _reject("wrong_issuer")

    def _audience(self, payload: Mapping[str, Any]) -> str:
        cfg = self._config
        raw = payload.get("aud")
        if cfg.audience_mode == "client_id":
            # RFC 7519 4.1.3: a token that names an audience is only for that audience.
            if raw is not None:
                raise _reject("wrong_audience")
            if cfg.claims.client_id is None:  # refused by the configuration; closed default
                raise _reject("wrong_client")
            client = _required_str(payload, cfg.claims.client_id)
            if client not in cfg.client_ids:
                raise _reject("wrong_client")
            return client
        if raw is None:
            raise _reject("missing_claim")
        named = [raw] if isinstance(raw, str) else raw
        if not isinstance(named, list) or not all(isinstance(item, str) for item in named):
            raise _reject("malformed_token")
        accepted = set(named) & set(cfg.audiences)
        if not accepted:
            raise _reject("wrong_audience")
        if len(accepted) > 1:
            raise _reject("ambiguous_audience")
        return accepted.pop()

    def _check_tenant(self, payload: Mapping[str, Any]) -> None:
        path = self._config.claims.tenant
        if path is None:
            return
        value = _read(payload, path)
        if value is _MISSING:
            raise _reject("missing_claim")
        if value != self._config.tenant_label:
            raise _reject("wrong_tenant")

    def _check_required(self, payload: Mapping[str, Any]) -> None:
        for path, expected in self._config.required_claims:
            value = _read(payload, path)
            if value is _MISSING:
                raise _reject("missing_claim")
            if value != expected:
                raise _reject("claim_mismatch")

    def _lifetime(self, payload: Mapping[str, Any]) -> tuple[float, float, float]:
        cfg = self._config
        exp = _epoch(payload, "exp")
        iat = _epoch(payload, "iat")
        # Keycloak and Cognito access tokens carry no ``nbf``: the operator says so explicitly.
        nbf = iat if not cfg.require_nbf and "nbf" not in payload else _epoch(payload, "nbf")
        now = self._clock()
        if now >= exp + cfg.leeway_seconds:
            raise _reject("token_expired")
        if nbf > now + cfg.leeway_seconds or iat > now + cfg.leeway_seconds:
            raise _reject("token_not_yet_valid")
        return iat, nbf, exp

    def _claims(self, payload: Mapping[str, Any], audience: str) -> VerifiedClaims:
        cfg = self._config
        iat, nbf, exp = self._lifetime(payload)
        subject = _required_str(payload, cfg.claims.subject)
        if (
            not 0 < len(subject) <= _MAX_SUBJECT_LENGTH
            or subject != subject.strip()
            or not subject.isprintable()
        ):
            raise _reject("malformed_token")
        try:
            return VerifiedClaims(
                issuer_kind="oidc",
                cloud=cfg.cloud,
                issuer=cfg.issuer,
                audience=audience,
                tenant_id=cfg.tenant_label,
                object_id=subject,
                subject=subject,
                token_version=None,
                issued_at=_utc(iat),
                not_before=_utc(nbf),
                expires_at=_utc(exp),
                client_app_id=_optional_str(payload, cfg.claims.client_id),
                identity_type=self._identity_type(payload),
                roles=_str_list(payload, cfg.claims.roles),
                scopes=_scopes(payload, cfg.claims.scopes),
                groups=_str_list(payload, cfg.claims.groups),
            )
        except ValidationError:
            raise _reject("malformed_token") from None

    def _identity_type(self, payload: Mapping[str, Any]) -> Literal["user", "app"] | None:
        path = self._config.claims.identity_type
        if path is None:
            return None
        return "app" if _required_str(payload, path) in self._config.app_identity_values else "user"


def _read(payload: Mapping[str, Any], path: ClaimPath) -> Any:
    """The claim at ``path`` or ``_MISSING``. A nested path whose dotted spelling also exists as
    one top-level name is ambiguous, and a parent that is not an object is malformed."""
    if len(path) == 1:
        value = payload.get(path[0], _MISSING)
        return _MISSING if value is None else value
    if ".".join(path) in payload:
        raise _reject("ambiguous_claim")
    parent = payload.get(path[0])
    if parent is None:
        return _MISSING
    if not isinstance(parent, Mapping):
        raise _reject("malformed_token")
    value = parent.get(path[1], _MISSING)
    return _MISSING if value is None else value


def _required_str(payload: Mapping[str, Any], path: ClaimPath) -> str:
    value = _read(payload, path)
    if value is _MISSING:
        raise _reject("missing_claim")
    if not isinstance(value, str):
        raise _reject("malformed_token")
    return value


def _optional_str(payload: Mapping[str, Any], path: ClaimPath | None) -> str | None:
    if path is None or _read(payload, path) is _MISSING:
        return None
    return _required_str(payload, path)


def _str_list(payload: Mapping[str, Any], path: ClaimPath | None) -> tuple[str, ...]:
    """A mapped list claim. Absent means empty (a user without groups has no such claim)."""
    value = _MISSING if path is None else _read(payload, path)
    if value is _MISSING:
        return ()
    if (
        not isinstance(value, list)
        or len(value) > MAX_LIST_CLAIM_ITEMS
        or not all(isinstance(item, str) for item in value)
    ):
        raise _reject("malformed_token")
    return tuple(value)


def _scopes(payload: Mapping[str, Any], path: ClaimPath | None) -> tuple[str, ...]:
    """OAuth scopes: the standard space-separated string, or a list of strings."""
    if path is not None and isinstance(value := _read(payload, path), str):
        return tuple(value.split())
    return _str_list(payload, path)


def _epoch(payload: Mapping[str, Any], name: str) -> float:
    value = payload.get(name)
    if value is None:
        raise _reject("missing_claim")
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise _reject("malformed_token")
    return float(value)


def _utc(epoch: float) -> datetime:
    try:
        return datetime.fromtimestamp(epoch, tz=UTC)
    except (OverflowError, OSError, ValueError):
        raise _reject("malformed_token") from None


def create_oidc_validator(
    config: OidcIssuerConfig,
    http_client: AsyncHttpClient,
    *,
    clock: Clock = time.time,
    cache_ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
    min_refresh_interval_seconds: float = DEFAULT_MIN_REFRESH_INTERVAL_SECONDS,
) -> OidcValidator:
    """Startup wiring: the JWKS URL is always the pinned one of ``config``."""
    fetcher = HttpJwksFetcher(http_client, config.jwks_uri, allow_http=config.env == "local")
    cache = JwksCache(
        fetcher,
        clock=clock,
        ttl_seconds=cache_ttl_seconds,
        min_refresh_interval_seconds=min_refresh_interval_seconds,
    )
    return OidcValidator(config, cache, clock=clock)
