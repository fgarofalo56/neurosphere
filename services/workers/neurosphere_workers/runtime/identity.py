"""The worker's workload identity: scope derivation, permission recheck and the pseudonym key.

The worker has no end user. Its scope still comes from the one derivation path
(``ScopeDeriver.from_verified_claims`` over the Cosmos policy store), so it holds exactly the
domains the policy store grants its principal and loses them when the policy, a role expiry or a
revocation says so. There is no unrestricted bypass.

``EnvClaimsSource`` builds the ``VerifiedClaims`` of the worker's own workload principal from
configuration (``NS_WORKER_TENANT_ID``/``NS_AUTH_TENANT_ID`` and ``NS_WORKER_OBJECT_ID``); the
principal is only meaningful once an operator granted it in the policy store. With
``NS_WORKER_IDENTITY_AUDIENCE`` set (Entra only, #131), :class:`TokenClaimsSource` proves that the
process really runs as that principal: it requests a managed-identity token for that application
and validates it with the API's own validator before any scope is derived.
With ``NS_AUTH_PROVIDER=oidc`` (PRP-93) the claims carry the configured OIDC issuer and tenant
label instead, ``NS_WORKER_OBJECT_ID`` is the subject the issuer gives the worker's client, and
the tenant ids above are ignored. The complete ``NS_AUTH_OIDC_*`` configuration is required.

The principal pseudonym key MUST equal the API's, otherwise ``HMAC(tenant:oid)`` differs and the
worker principal is unknown to the policy store. The derivation below mirrors the API's resolver
(``neurosphere_api.runtime.pseudonym``; workers may not import ``services/api``):
``NS_AUTH_PSEUDONYM_KEY`` plus ``NS_AUTH_PSEUDONYM_KEY_REFERENCE`` from the platform's Key Vault
reference, or, only when ``NS_ENV=local``, the fixed public development key. On another
``NS_PLATFORM`` outside local both sides read the key through the platform's secret reader and
refuse a key value in the environment (PRP-94).
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Final, Literal

import httpx
from neurosphere_core.auth.jwt import JwtConfig, VerifiedClaims, create_jwt_validator
from neurosphere_core.auth.jwt.config import normalize_tenant_id
from neurosphere_core.auth.oidc import OidcIssuerConfig, load_oidc_config
from neurosphere_core.auth.revocation import (
    DEFAULT_REVOCATION_CONTAINER,
    CachedRevocationChecker,
    load_revocation_settings,
)
from neurosphere_core.auth.scope import (
    PrincipalPseudonymizer,
    PseudonymKey,
    ScopeDerivationConfig,
    ScopeDeriver,
)
from neurosphere_core.auth.scope.pseudonym import MIN_KEY_BYTES
from neurosphere_core.cloud import Settings, load_settings
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
)
from neurosphere_core.platform.secret_refs import deployment_target, read_named_secret
from neurosphere_core.platform.target import DeploymentTarget
from pydantic import ValidationError

from neurosphere_workers.projections.catalog import ClaimsSource, WorkloadScopeProvider
from neurosphere_workers.runtime.backends import WorkerPortName, select_worker_backends
from neurosphere_workers.runtime.roles import RoleConfigError
from neurosphere_workers.runtime.settings import AuthSettings, StoreSettings, WorkerSettings

if TYPE_CHECKING:
    from neurosphere_core.auth.scope import CosmosPolicyRepository

# Vendor-neutral alias: the document-store client is built by the provider backend, passed opaquely.
type CosmosClient = Any

__all__ = [
    "EnvClaimsSource",
    "PolicyStack",
    "TokenClaimsSource",
    "WorkerIdentity",
    "build_identity",
    "build_policy_stack",
    "resolve_pseudonym_key",
]

#: Same placeholder reference and label as ``neurosphere_api.runtime.pseudonym`` (a test pins it).
LOCAL_DEV_PSEUDONYM_KEY_REFERENCE: Final = (
    "https://ns-local-dev-only.vault.azure.net/secrets/local-dev-principal-pseudonym-key"
)
_LOCAL_DEV_LABEL: Final = b"neurosphere/local-dev/principal-pseudonym/v1"
_CLAIMS_LIFETIME: Final = timedelta(hours=1)
_AUDIENCE: Final = "neurosphere-worker"
_log = logging.getLogger("neurosphere_workers.runtime")


def _read_key(auth: AuthSettings, target: DeploymentTarget) -> PseudonymKey:
    """The key from the platform's secret reader; no value is taken from a setting."""
    if auth.pseudonym_key is not None and auth.pseudonym_key.get_secret_value():
        raise RoleConfigError("static_credential_refused")
    if auth.pseudonym_key_reference is None:
        raise RoleConfigError("pseudonym_key_reference_missing")
    try:
        value = read_named_secret(auth.pseudonym_key_reference, load_settings())
        return PseudonymKey(
            value.get_secret_value().encode("utf-8"),
            reference=auth.pseudonym_key_reference,
            platform=target.value,
        )
    except (InvalidSchemaError, ValueError):  # no such reference here, or too short
        reason = "pseudonym_key_invalid"
    except NeuroSphereError as exc:
        # A refused configuration keeps its own reason, so the operator sees what to change.
        refused = exc.reason in ("static_credential_refused", "cloudauth_config")
        reason = exc.reason if refused and exc.reason else "pseudonym_key_unavailable"
    raise RoleConfigError(reason)


def resolve_pseudonym_key(auth: AuthSettings, *, env: str) -> PseudonymKey:
    target = deployment_target()
    if target is not DeploymentTarget.AZURE and env != "local":
        return _read_key(auth, target)
    secret = auth.pseudonym_key
    value = secret.get_secret_value() if secret is not None else ""
    if not value:
        if env == "local":
            return PseudonymKey(
                hashlib.sha256(_LOCAL_DEV_LABEL).digest(),
                reference=LOCAL_DEV_PSEUDONYM_KEY_REFERENCE,
            )
        raise RoleConfigError("pseudonym_key_missing")
    if auth.pseudonym_key_reference is None:
        raise RoleConfigError("pseudonym_key_reference_missing")
    material = value.encode("utf-8")
    if len(material) < MIN_KEY_BYTES:
        raise RoleConfigError("pseudonym_key_invalid")
    try:
        return PseudonymKey(material, reference=auth.pseudonym_key_reference)
    except ValueError:
        raise RoleConfigError("pseudonym_key_invalid") from None


def _oidc_issuer(settings: Settings, auth: AuthSettings) -> OidcIssuerConfig | None:
    """The configured OIDC issuer, or ``None`` on an Entra deployment."""
    if auth.provider != "oidc":
        return None
    try:
        return load_oidc_config(settings)
    except InvalidSchemaError as exc:
        raise RoleConfigError(exc.reason or "oidc_config_invalid") from None


class EnvClaimsSource:
    """``ClaimsSource`` for the worker's own workload principal (``identity_type == "app"``).

    The identity provider is read from ``NS_AUTH_PROVIDER`` (the API builds this source too, for
    its executor scope, with the tenant of the composed deriver).
    """

    def __init__(self, settings: Settings, *, tenant_id: str, object_id: str) -> None:
        self._cloud = settings.cloud_profile.cloud
        self._login_host = settings.cloud_profile.login_host
        self._tenant = tenant_id
        self._object_id = object_id
        self._oidc = _oidc_issuer(settings, AuthSettings())

    async def claims(self) -> VerifiedClaims:
        now = datetime.now(UTC)
        if self._oidc is not None:
            return VerifiedClaims(
                issuer_kind="oidc",
                cloud=self._cloud,
                issuer=self._oidc.issuer,
                audience=_AUDIENCE,
                tenant_id=self._oidc.tenant_label,
                object_id=self._object_id,
                subject=self._object_id,
                token_version=None,
                issued_at=now - timedelta(seconds=60),
                not_before=now - timedelta(seconds=60),
                expires_at=now + _CLAIMS_LIFETIME,
                identity_type="app",
            )
        return VerifiedClaims(
            issuer_kind="entra",
            cloud=self._cloud,
            issuer=f"https://{self._login_host}/{self._tenant}/v2.0",
            audience=_AUDIENCE,
            tenant_id=self._tenant,
            object_id=self._object_id,
            subject=f"worker-{self._object_id[:8]}",
            token_version="2.0",  # noqa: S106 - JWT version label, not a secret
            issued_at=now - timedelta(seconds=60),
            not_before=now - timedelta(seconds=60),
            expires_at=now + _CLAIMS_LIFETIME,
            identity_type="app",
        )


async def _managed_identity_token(login_host: str, scope: str) -> str:
    # Lazy: the Azure identity SDK loads only when the check is on.
    from neurosphere_workers.connector_config.keyvault import default_credential_factory

    credential = default_credential_factory(login_host, None)
    try:
        return str((await asyncio.to_thread(credential.get_token, scope)).token)
    finally:
        credential.close()


class TokenClaimsSource:
    """Claims from a validated managed-identity token instead of configuration (Entra only).

    The token must carry the configured tenant and audience, a valid signature, and the object id
    of ``NS_WORKER_OBJECT_ID``; anything else denies the scope. The token is used once, here, and
    is neither kept nor sent anywhere.
    """

    def __init__(
        self,
        config: JwtConfig,
        *,
        login_host: str,
        audience: str,
        object_id: str,
        fetch: Callable[[str, str], Awaitable[str]] = _managed_identity_token,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._config = config
        self._login_host = login_host
        self._scope = f"{audience}/.default"
        self._object_id = object_id.lower()
        self._fetch = fetch
        self._transport = transport

    async def claims(self) -> VerifiedClaims:
        token = None
        try:
            token = await self._fetch(self._login_host, self._scope)
        except Exception:
            _log.warning(
                "the managed identity gave no token",
                extra={"event": "worker.identity_unavailable"},
            )
        if token is None:
            raise DependencyTransientError(
                "the worker identity is unavailable", reason="worker_identity_unavailable"
            )
        async with httpx.AsyncClient(
            transport=self._transport, timeout=10.0, follow_redirects=False
        ) as client:
            claims = await create_jwt_validator(self._config, client).validate(token)
        if claims.identity_type != "app" or claims.object_id.lower() != self._object_id:
            raise ForbiddenError("the worker runs as another identity", reason="worker_identity")
        return claims


def _claims_source(
    settings: Settings, stack: PolicyStack, worker: WorkerSettings, object_id: str
) -> ClaimsSource:
    audience = worker.identity_audience
    if audience is None:
        return EnvClaimsSource(settings, tenant_id=stack.tenant_id, object_id=object_id)
    if stack.provider != "entra" or settings.platform is not DeploymentTarget.AZURE:
        raise RoleConfigError("worker_identity_audience_unsupported")
    try:
        config = JwtConfig.from_settings(
            settings, tenant_id=stack.tenant_id, audiences=(normalize_tenant_id(audience),)
        )
    except (InvalidSchemaError, ValueError):  # not the client id of an application
        raise RoleConfigError("worker_identity_audience_invalid") from None
    return TokenClaimsSource(
        config,
        login_host=settings.cloud_profile.login_host,
        audience=audience,
        object_id=object_id,
    )


@dataclass(frozen=True, slots=True)
class PolicyStack:
    """Policy store and revocation checker (what the permission recheck needs)."""

    policy: CosmosPolicyRepository
    revocation: CachedRevocationChecker
    key: PseudonymKey
    tenant_id: str
    provider: Literal["entra", "oidc"] = "entra"


def build_policy_stack(
    settings: Settings,
    *,
    cosmos: CosmosClient,
    auth: AuthSettings,
    store: StoreSettings,
    tenant_id: str | None,
) -> PolicyStack:
    """Raises ``RoleConfigError`` (terminal for the role) for a missing tenant or key."""
    oidc = _oidc_issuer(settings, auth)
    tenant = _entra_tenant(tenant_id) if oidc is None else oidc.tenant_label
    key = resolve_pseudonym_key(auth, env=settings.env)
    try:
        revocation_settings = load_revocation_settings()
    except ValidationError:
        raise RoleConfigError("revocation_settings_invalid") from None
    # The platform backend builds the stores (Cosmos on Azure; refuses elsewhere).
    policy, revocation_store = select_worker_backends(settings).port(
        WorkerPortName.policy_stack_stores,
        settings,
        documents=cosmos,
        database=store.database,
        policy_container=auth.policy_container,
        revocation_container=DEFAULT_REVOCATION_CONTAINER,
        retention_seconds=revocation_settings.retention_seconds,
    )
    checker = CachedRevocationChecker.from_settings(revocation_store, revocation_settings)
    return PolicyStack(
        policy=policy, revocation=checker, key=key, tenant_id=tenant, provider=auth.provider
    )


def _entra_tenant(tenant_id: str | None) -> str:
    if tenant_id is None:
        raise RoleConfigError("tenant_id_missing")
    try:
        return normalize_tenant_id(tenant_id)
    except ValueError:
        raise RoleConfigError("tenant_id_invalid") from None


class WorkerIdentity:
    """The worker's scope provider over a :class:`PolicyStack`."""

    def __init__(self, *, deriver: ScopeDeriver, scope_provider: WorkloadScopeProvider) -> None:
        self.deriver = deriver
        self.scope_provider = scope_provider


def build_identity(
    settings: Settings,
    *,
    stack: PolicyStack,
    worker: WorkerSettings,
    customer_id: str,
) -> WorkerIdentity:
    """Raises ``RoleConfigError`` when the worker's own object id is not configured."""
    if worker.object_id is None:
        raise RoleConfigError("worker_object_id_missing")
    try:
        config = ScopeDerivationConfig(
            cloud=settings.cloud_profile.cloud,
            provider=stack.provider,
            tenant_id=stack.tenant_id,
            customer_id=customer_id,
        )
    except ValidationError:
        raise RoleConfigError("scope_config_invalid") from None
    deriver = ScopeDeriver(
        config,
        policy_repository=stack.policy,
        pseudonymizer=PrincipalPseudonymizer(stack.key),
        revocation_checker=stack.revocation,
    )
    claims = _claims_source(settings, stack, worker, worker.object_id)
    return WorkerIdentity(deriver=deriver, scope_provider=WorkloadScopeProvider(deriver, claims))
