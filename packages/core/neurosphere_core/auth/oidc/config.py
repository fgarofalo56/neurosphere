"""Generic OIDC issuer configuration (``NS_AUTH_OIDC_*``, PRP-93). Everything is explicit.

One deployment trusts exactly one issuer. The issuer string, the JWKS URI, the audiences (or the
client ids of an issuer whose access tokens carry no ``aud``), the tenant label and the claim map
come from the operator; nothing is discovered at run time and nothing is taken from a token. Any
missing or doubtful value refuses the whole configuration with one reason code of
:data:`CONFIG_REASONS`; the message never repeats a configured value.

``http`` is accepted for the issuer (and then for a JWKS URI on the same origin) only with
``NS_ENV=local``. The dev issuer of ``auth.jwt`` cannot be named here outside local, and neither
can an Entra authority: those have their own, stricter provider (``NS_AUTH_PROVIDER=entra``).
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Annotated, Any, Final, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from neurosphere_core.auth.jwt.config import (
    DEFAULT_LEEWAY_SECONDS,
    DEV_ISSUER_BASE,
    MAX_LEEWAY_SECONDS,
    Env,
    entra_issuers,
)
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue

__all__ = [
    "CONFIG_REASONS",
    "ENV_PREFIX",
    "AudienceMode",
    "ClaimMap",
    "ClaimPath",
    "OidcIssuerConfig",
    "OidcSettings",
    "is_usable_subject",
    "load_oidc_config",
    "parse_claim_path",
]

ENV_PREFIX: Final = "NS_AUTH_OIDC_"
AudienceMode = Literal["aud", "client_id"]
#: A top-level claim name, or a parent object and a member of it (Keycloak ``realm_access.roles``).
ClaimPath = tuple[str, ...]

_FALLBACK_REASON: Final = "oidc_config_invalid"
#: Reason code to message. A code is what readiness shows; no message carries a configured value.
CONFIG_REASONS: Final[Mapping[str, str]] = {
    "oidc_government_unsupported": "generic OIDC is not available in the Government cloud",
    "oidc_issuer_missing": "the issuer is required",
    "oidc_issuer_invalid": "the issuer must be a plain lowercase-host URL without query",
    "oidc_issuer_not_https": "an http issuer is allowed only when NS_ENV=local",
    "oidc_issuer_is_entra": "an Entra authority must use NS_AUTH_PROVIDER=entra",
    "oidc_dev_issuer_outside_local": "the dev issuer may be used only when NS_ENV=local",
    "oidc_jwks_uri_missing": "the JWKS URI is required",
    "oidc_jwks_uri_invalid": "the JWKS URI must be a plain lowercase-host URL with a path",
    "oidc_jwks_uri_not_https": "the JWKS URI must use https",
    "oidc_jwks_origin_mismatch": "the JWKS URI is not on the issuer's or the allowed origin",
    "oidc_jwks_allowed_origin_invalid": "the allowed JWKS origin must be scheme://host[:port]",
    "oidc_audiences_missing": "at least one audience is required",
    "oidc_audience_invalid": "audiences and client ids must be explicit, without a wildcard",
    "oidc_audience_mode_conflict": "audiences and client ids belong to different audience modes",
    "oidc_client_ids_missing": "client_id mode needs at least one client id",
    "oidc_client_id_claim_missing": "client_id mode needs the client id claim",
    "oidc_tenant_label_missing": "the tenant label is required",
    "oidc_tenant_label_invalid": "the tenant label must match [a-z0-9._-]{1,128}",
    "oidc_subject_claim_missing": "the subject claim is required",
    "oidc_claim_path_invalid": "a claim must be a top-level name or parent.member",
    "oidc_required_claims_invalid": "required claims must be unique name=value pairs",
    "oidc_identity_type_incomplete": "the identity type claim and its app values go together",
    "oidc_owner_subject_invalid": "the owner subject must be one a token could carry",
    "oidc_owner_domains_invalid": "owner domains must be domain ids and need an owner subject",
    "oidc_unknown_setting": "an environment variable with the NS_AUTH_OIDC_ prefix is unknown",
    _FALLBACK_REASON: "invalid OIDC configuration",
}

_URL: Final = re.compile(
    r"(?P<scheme>https?)://(?P<host>[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?)"
    r"(?::(?P<port>[0-9]{1,5}))?(?P<path>/[A-Za-z0-9._~%!$&'()*+,;=:@/-]*)?"
)
_MAX_URL: Final = 512
_DEFAULT_PORT: Final = {"https": 443, "http": 80}
_CLAIM_NAME: Final = re.compile(r"[A-Za-z0-9_:-]{1,128}")
_TENANT_LABEL: Final = re.compile(r"[a-z0-9._-]{1,128}")
_DOMAIN_ID: Final = re.compile(r"commercial:[a-z0-9._-]+:[a-z0-9._-]+:domain:[a-z0-9._=-]+")
MAX_SUBJECT_LENGTH: Final = 128


def _refusal(reason: str) -> PydanticCustomError:
    # The reason is the pydantic error type, so ``_invalid`` can read it back.
    return PydanticCustomError(reason, CONFIG_REASONS[reason])  # pyright: ignore[reportArgumentType]


class _Url:
    """An absolute URL split by an anchored pattern (``urlsplit`` drops control characters)."""

    __slots__ = ("host", "origin", "path", "scheme")

    def __init__(self, value: str, reason: str) -> None:
        match = _URL.fullmatch(value) if len(value) <= _MAX_URL else None
        if match is None:
            raise _refusal(reason)
        self.scheme: str = match["scheme"]
        self.host: str = match["host"]
        self.path: str = match["path"] or ""
        port = int(match["port"]) if match["port"] else _DEFAULT_PORT[self.scheme]
        self.origin = (self.scheme, self.host, port)


_DEV_HOST: Final = _Url(DEV_ISSUER_BASE, "oidc_issuer_invalid").host
_ENTRA_HOSTS: Final = frozenset(
    _Url(issuer, "oidc_issuer_invalid").host
    for cloud in CloudName
    for issuer in entra_issuers(cloud, "tenant")
)


def parse_claim_path(value: str) -> ClaimPath:
    """``name`` or ``parent.member``; anything else is refused."""
    path = tuple(value.split("."))
    if len(path) > 2 or not all(_CLAIM_NAME.fullmatch(part) for part in path):
        raise _refusal("oidc_claim_path_invalid")
    return path


def is_usable_subject(value: str) -> bool:
    """The rule the validator applies to a token's subject, so a configured one can match."""
    return 0 < len(value) <= MAX_SUBJECT_LENGTH and value == value.strip() and value.isprintable()


def _claim_path(value: Any) -> Any:
    return parse_claim_path(value) if isinstance(value, str) else value


class ClaimMap(BaseModel):
    """Which claim carries what. Only ``subject`` is an identity; roles, groups and scopes are
    copied for display and audit and are never read as authority on an OIDC deployment."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    subject: ClaimPath
    tenant: ClaimPath | None = None
    client_id: ClaimPath | None = None
    roles: ClaimPath | None = None
    groups: ClaimPath | None = None
    scopes: ClaimPath | None = None
    identity_type: ClaimPath | None = None

    @field_validator("*", mode="before")
    @classmethod
    def _path(cls, value: Any) -> Any:
        return _claim_path(value)


class OidcIssuerConfig(BaseModel):
    """Validated, frozen token-validation settings for exactly one generic OIDC issuer."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    env: Env
    cloud: CloudName
    issuer: str
    jwks_uri: str
    jwks_allowed_origin: str | None = None
    audience_mode: AudienceMode = "aud"
    audiences: tuple[str, ...] = Field(default=(), max_length=8)
    client_ids: tuple[str, ...] = Field(default=(), max_length=8)
    tenant_label: str
    claims: ClaimMap
    app_identity_values: tuple[str, ...] = Field(default=(), max_length=8)
    required_claims: tuple[tuple[ClaimPath, str], ...] = Field(default=(), max_length=16)
    #: ``nbf`` is required unless the operator states that the issuer never sends it.
    require_nbf: bool = True
    leeway_seconds: int = Field(default=DEFAULT_LEEWAY_SECONDS, ge=0, le=MAX_LEEWAY_SECONDS)
    #: The deployment owner: whose policy-store row the API writes at its first start (#730).
    owner_subject: str | None = Field(default=None, repr=False)
    #: Domains that row names besides the registered ones and the customer control domain.
    owner_domains: tuple[str, ...] = Field(default=(), max_length=64)

    @field_validator("cloud")
    @classmethod
    def _not_government(cls, value: CloudName) -> CloudName:
        if value is not CloudName.COMMERCIAL:
            raise _refusal("oidc_government_unsupported")
        return value

    @field_validator("tenant_label")
    @classmethod
    def _label(cls, value: str) -> str:
        if _TENANT_LABEL.fullmatch(value) is None:
            raise _refusal("oidc_tenant_label_invalid")
        return value

    @field_validator("audiences", "client_ids")
    @classmethod
    def _explicit(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for item in value:
            if not item.strip() or item != item.strip() or "*" in item:
                raise _refusal("oidc_audience_invalid")
        return value

    @field_validator("required_claims")
    @classmethod
    def _unique_required(
        cls, value: tuple[tuple[ClaimPath, str], ...]
    ) -> tuple[tuple[ClaimPath, str], ...]:
        paths = [path for path, _ in value]
        if len(set(paths)) != len(paths) or not all(expected for _, expected in value):
            raise _refusal("oidc_required_claims_invalid")
        return value

    @model_validator(mode="after")
    def _trusted_urls(self) -> Self:
        local = self.env == "local"
        issuer = _Url(self.issuer, "oidc_issuer_invalid")
        jwks = _Url(self.jwks_uri, "oidc_jwks_uri_invalid")
        if jwks.path in ("", "/"):
            raise _refusal("oidc_jwks_uri_invalid")
        origins = {issuer.origin}
        hosts = {issuer.host, jwks.host}
        if self.jwks_allowed_origin is not None:
            allowed = _Url(self.jwks_allowed_origin, "oidc_jwks_allowed_origin_invalid")
            if allowed.path or (allowed.scheme != "https" and not local):
                raise _refusal("oidc_jwks_allowed_origin_invalid")
            origins.add(allowed.origin)
            hosts.add(allowed.host)
        if not local and _DEV_HOST in hosts:
            raise _refusal("oidc_dev_issuer_outside_local")
        if issuer.host in _ENTRA_HOSTS:
            raise _refusal("oidc_issuer_is_entra")
        if issuer.scheme != "https" and not local:
            raise _refusal("oidc_issuer_not_https")
        # A local http issuer serves its keys over http as well; an https issuer never does.
        if jwks.scheme != "https" and not (local and issuer.scheme == "http"):
            raise _refusal("oidc_jwks_uri_not_https")
        if jwks.origin not in origins:
            raise _refusal("oidc_jwks_origin_mismatch")
        return self

    @model_validator(mode="after")
    def _audience_binding(self) -> Self:
        if self.audience_mode == "aud":
            if self.client_ids:
                raise _refusal("oidc_audience_mode_conflict")
            if not self.audiences:
                raise _refusal("oidc_audiences_missing")
            return self
        if self.audiences:
            raise _refusal("oidc_audience_mode_conflict")
        if self.claims.client_id is None:
            raise _refusal("oidc_client_id_claim_missing")
        if not self.client_ids:
            raise _refusal("oidc_client_ids_missing")
        return self

    @model_validator(mode="after")
    def _owner(self) -> Self:
        if self.owner_subject is not None and not is_usable_subject(self.owner_subject):
            raise _refusal("oidc_owner_subject_invalid")
        if self.owner_domains and self.owner_subject is None:
            raise _refusal("oidc_owner_domains_invalid")
        if not all(_DOMAIN_ID.fullmatch(d) and len(d) <= 512 for d in self.owner_domains):
            raise _refusal("oidc_owner_domains_invalid")
        return self

    @model_validator(mode="after")
    def _identity_type_complete(self) -> Self:
        if (self.claims.identity_type is None) != (not self.app_identity_values):
            raise _refusal("oidc_identity_type_incomplete")
        return self

    @property
    def tenant_id(self) -> str:
        """The tenant binding, under the name ``JwtConfig`` and the scope deriver use."""
        return self.tenant_label

    @property
    def dev_issuer(self) -> None:
        """Never one: what requires the local dev issuer (stdio MCP) refuses this provider."""
        return None

    @property
    def accepted_audiences(self) -> tuple[str, ...]:
        """What a token must name: the audiences, or the client ids in ``client_id`` mode."""
        return self.audiences if self.audience_mode == "aud" else self.client_ids

    def for_audiences(self, audiences: tuple[str, ...]) -> OidcIssuerConfig:
        """The same issuer bound to another resource (the MCP server), validated again."""
        field = "audiences" if self.audience_mode == "aud" else "client_ids"
        values = {name: getattr(self, name) for name in type(self).model_fields}
        return _build({**values, field: audiences})


def _split_commas(value: Any) -> Any:
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    return value


class OidcSettings(BaseSettings):
    """``NS_AUTH_OIDC_*`` as written by the operator. :func:`load_oidc_config` validates it."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, frozen=True, extra="ignore", hide_input_in_errors=True
    )

    issuer: str | None = None
    jwks_uri: str | None = None
    jwks_allowed_origin: str | None = None
    audiences: Annotated[tuple[str, ...], NoDecode] = ()
    audience_mode: str | None = None
    client_id_claim: str | None = None
    client_ids: Annotated[tuple[str, ...], NoDecode] = ()
    tenant_label: str | None = None
    tenant_claim: str | None = None
    subject_claim: str | None = None
    roles_claim: str | None = None
    groups_claim: str | None = None
    scopes_claim: str | None = None
    identity_type_claim: str | None = None
    app_identity_values: Annotated[tuple[str, ...], NoDecode] = ()
    #: ``name=value`` pairs separated by commas, for example ``token_use=access``.
    required_claims: Annotated[tuple[str, ...], NoDecode] = ()
    require_nbf: bool = True
    leeway_seconds: int = DEFAULT_LEEWAY_SECONDS
    owner_subject: str | None = Field(default=None, repr=False)
    owner_domains: Annotated[tuple[str, ...], NoDecode] = ()

    @field_validator("*", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: Any, info: Any) -> Any:
        if not isinstance(value, str):
            return value
        value = value.strip()
        default = cls.model_fields[info.field_name].default
        if isinstance(default, tuple):
            return _split_commas(value)
        return value or default

    def to_config(self, settings: Settings) -> OidcIssuerConfig:
        claims = {
            "subject": self.subject_claim,
            "tenant": self.tenant_claim,
            "client_id": self.client_id_claim,
            "roles": self.roles_claim,
            "groups": self.groups_claim,
            "scopes": self.scopes_claim,
            "identity_type": self.identity_type_claim,
        }
        values: dict[str, Any] = {
            "env": settings.env,
            "cloud": settings.cloud_profile.cloud,
            "issuer": self.issuer,
            "jwks_uri": self.jwks_uri,
            "jwks_allowed_origin": self.jwks_allowed_origin,
            "audience_mode": self.audience_mode,
            "audiences": self.audiences,
            "client_ids": self.client_ids,
            "tenant_label": self.tenant_label,
            "claims": {name: value for name, value in claims.items() if value is not None},
            "app_identity_values": self.app_identity_values,
            "required_claims": tuple(_required_claim(item) for item in self.required_claims),
            "require_nbf": self.require_nbf,
            "leeway_seconds": self.leeway_seconds,
            "owner_subject": self.owner_subject,
            "owner_domains": self.owner_domains,
        }
        return _build({name: value for name, value in values.items() if value is not None})


def _required_claim(item: str) -> tuple[ClaimPath, str]:
    name, separator, expected = item.partition("=")
    if not separator or not expected.strip():
        raise _invalid("oidc_required_claims_invalid")
    try:
        return parse_claim_path(name.strip()), expected.strip()
    except PydanticCustomError:
        raise _invalid("oidc_claim_path_invalid") from None


def _invalid(reason: str) -> InvalidSchemaError:
    message = CONFIG_REASONS[reason]
    return InvalidSchemaError(
        "invalid OIDC configuration", errors=[ValidationIssue("/", message)], reason=reason
    )


def _reason_of(exc: ValidationError) -> str:
    """The first known reason, a missing field first (it explains the most)."""
    errors = exc.errors(include_input=False, include_url=False, include_context=False)
    for error in errors:
        if error["type"] == "missing":
            name = {"subject": "subject_claim"}.get(str(error["loc"][-1]), str(error["loc"][-1]))
            reason = f"oidc_{name}_missing"
            if reason in CONFIG_REASONS:
                return reason
    return next((e["type"] for e in errors if e["type"] in CONFIG_REASONS), _FALLBACK_REASON)


def _build(values: Mapping[str, Any]) -> OidcIssuerConfig:
    try:
        return OidcIssuerConfig(**values)
    except ValidationError as exc:
        raise _invalid(_reason_of(exc)) from None


def _refuse_unknown_names() -> None:
    """A misspelled ``NS_AUTH_OIDC_*`` name would silently drop a check (#742).

    Names are compared without case, as pydantic-settings reads them. Neither the name nor the
    value is repeated.
    """
    known = {f"{ENV_PREFIX}{name}".upper() for name in OidcSettings.model_fields}
    if any(n.upper().startswith(ENV_PREFIX) and n.upper() not in known for n in os.environ):
        raise _invalid("oidc_unknown_setting")


def load_oidc_config(settings: Settings, oidc: OidcSettings | None = None) -> OidcIssuerConfig:
    """Read and validate ``NS_AUTH_OIDC_*``. Every fault raises ``invalid_schema`` whose reason
    is one of :data:`CONFIG_REASONS`; there is no permissive default."""
    if settings.cloud_profile.cloud is not CloudName.COMMERCIAL:
        raise _invalid("oidc_government_unsupported")
    if oidc is None:
        _refuse_unknown_names()
    try:
        raw = oidc or OidcSettings()
    except ValidationError:
        raise _invalid(_FALLBACK_REASON) from None
    return raw.to_config(settings)
