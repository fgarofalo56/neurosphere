"""``TokenProvider`` implementations: database sign-in, model endpoints, secrets as bearer tokens.

* :class:`RdsTokenProvider`: an RDS IAM token for one endpoint and user. It is a presigned URL
  without its scheme, valid 15 minutes, and AWS accepts only the instance endpoint, not a custom
  DNS name (https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.IAMDBAuth.html,
  read 2026-12-28).
* :class:`GoogleTokenProvider`: an access token of the GKE identity. Cloud SQL takes one as the
  password over TLS, without the proxy
  (https://docs.cloud.google.com/sql/docs/postgres/iam-authentication, read 2026-12-28).
* :class:`SecretTokenProvider`: a secret named by a reference, read again after
  :data:`SECRET_AGE_SECONDS`. A failed read is raised; the old value is not used beyond that age.

None of them logs, and their errors carry a reason code only.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Final

from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.ports.secrets import SecretReader
from neurosphere_core.platform.ports.tokens import AccessToken, TokenProvider
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.errors import (
    CREDENTIAL_UNAVAILABLE,
    REFERENCE_INVALID,
    SETTINGS_INVALID,
    WorkloadIdentityError,
    config_error,
    contained,
)
from neurosphere_adapters_cloudauth.regions import AWS_REGIONS
from neurosphere_adapters_cloudauth.tokens.cache import TokenCache
from neurosphere_adapters_cloudauth.tokens.metadata import SQL_LOGIN, GkeIdentity

if TYPE_CHECKING:
    from botocore.credentials import Credentials

__all__ = [
    "SECRET_AGE_SECONDS",
    "GoogleTokenProvider",
    "ModelTokenProvider",
    "RdsTokenProvider",
    "SecretTokenProvider",
    "bearer",
    "rds_provider",
]

#: A rotated secret is used after at most this long, without a restart.
SECRET_AGE_SECONDS: Final = 60
RDS_TOKEN_SECONDS: Final = 900
_SCHEME: Final = "https://"
_RDS_HOST: Final = re.compile(r"[a-z0-9]([a-z0-9-]{0,62}[a-z0-9])?(\.[a-z0-9-]{1,63}){1,3}")
_DB_USER: Final = re.compile(r"[A-Za-z0-9_.@-]{1,128}")


class RdsTokenProvider:
    def __init__(
        self,
        credentials: Credentials,
        *,
        host: str,
        port: int,
        user: str,
        region: str,
        role: str,
        clock: Callable[[], float] = time.time,
    ) -> None:
        suffix = f".{region}.rds.amazonaws.com"
        if region not in AWS_REGIONS or not host.endswith(suffix):
            raise config_error(
                SETTINGS_INVALID, "NS_POSTGRES_HOST", "must be an RDS endpoint in the AWS region"
            )
        if _RDS_HOST.fullmatch(host.removesuffix(suffix)) is None or not 0 < port < 65536:
            raise config_error(SETTINGS_INVALID, "NS_POSTGRES_HOST", "must be an RDS endpoint")
        if _DB_USER.fullmatch(user) is None:
            raise config_error(SETTINGS_INVALID, "NS_POSTGRES_USER", "must be a database user")
        self._credentials = credentials
        self._host, self._port, self._user, self._region = host, port, user, region
        self._key = (role, host, port, user, region)
        self._clock = clock
        self._cache = TokenCache(clock=clock)

    def _sign(self) -> AccessToken:
        from urllib.parse import quote

        from neurosphere_adapters_cloudauth.tokens.aws import presigned_query

        made = int(self._clock())
        signed = presigned_query(
            f"{_SCHEME}{self._host}:{self._port}/?Action=connect&DBUser={quote(self._user)}",
            service="rds-db",
            region=self._region,
            credentials=self._credentials,
            expires=RDS_TOKEN_SECONDS,
        )
        return AccessToken(
            token=SecretStr(signed[len(_SCHEME) :]), expires_on=made + RDS_TOKEN_SECONDS
        )

    async def _fetch(self) -> AccessToken:
        return await contained(
            asyncio.to_thread(self._sign), WorkloadIdentityError, WorkloadIdentityError
        )

    async def get_token(self, *scopes: str) -> AccessToken:
        if scopes:
            raise WorkloadIdentityError
        return await self._cache.get(self._key, self._fetch)

    async def close(self) -> None:
        self._cache.clear()


def rds_provider(
    credentials: Credentials, environ: Mapping[str, str], *, region: str, role: str
) -> RdsTokenProvider:
    """For the database ``NS_POSTGRES_*`` names (validated by the PostgreSQL package itself)."""
    values = {k.upper(): v.strip() for k, v in environ.items()}
    port = values.get("NS_POSTGRES_PORT") or "5432"
    if not port.isdigit():
        raise config_error(SETTINGS_INVALID, "NS_POSTGRES_PORT", "must be a port number")
    return RdsTokenProvider(
        credentials,
        host=values.get("NS_POSTGRES_HOST", ""),
        port=int(port),
        user=values.get("NS_POSTGRES_USER", ""),
        region=region,
        role=role,
    )


class GoogleTokenProvider:
    """``default_scopes`` apply when the caller names none."""

    def __init__(self, identity: GkeIdentity, *default_scopes: str) -> None:
        self._identity = identity
        self._default = default_scopes or (SQL_LOGIN,)
        self._cache = TokenCache()

    async def get_token(self, *scopes: str) -> AccessToken:
        wanted = scopes or self._default

        async def fetch() -> AccessToken:
            return await asyncio.to_thread(self._identity.fetch, *wanted)

        return await self._cache.get((self._identity.subject, *wanted), fetch)

    async def close(self) -> None:
        self._cache.clear()


def _secret_unavailable() -> DependencyTransientError:
    """The provider failed just now: the client may try again (a refused reference may not)."""
    return DependencyTransientError(CREDENTIAL_UNAVAILABLE, reason=CREDENTIAL_UNAVAILABLE)


class SecretTokenProvider:
    def __init__(
        self,
        reader: SecretReader,
        reference: CredentialReference,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._reader = reader
        self._reference = reference
        self._clock = clock
        self._held: AccessToken | None = None
        self._lock = asyncio.Lock()

    def __repr__(self) -> str:
        return "SecretTokenProvider(...)"

    async def _read(self) -> SecretStr:
        try:
            return await self._reader.read(self._reference)
        except PortUnavailableError as exc:
            if exc.reason == REFERENCE_INVALID:
                raise
            raise _secret_unavailable() from None

    async def get_token(self, *scopes: str) -> AccessToken:
        """The secret. ``expires_on`` is when it is read again, not a property of the secret."""
        async with self._lock:
            held = self._held
            if held is not None and held.expires_on > self._clock():
                return held
            self._held = None  # a failed read must not leave the old value behind
            value = await contained(self._read(), PortUnavailableError, _secret_unavailable)
            self._held = AccessToken(
                token=value, expires_on=int(self._clock()) + SECRET_AGE_SECONDS
            )
            return self._held

    async def close(self) -> None:
        self._held = None


class ModelTokenProvider:
    """Google scopes go to the Google identity; without a scope the referenced secret is used."""

    def __init__(self, google: TokenProvider | None, secret: TokenProvider | None) -> None:
        if google is None and secret is None:
            raise PortUnavailableError(
                "model_credential_unconfigured",
                "no workload identity or NS_SECRETS_MODEL_TOKEN_REFERENCE is configured",
            )
        self._google = google
        self._secret = secret

    async def get_token(self, *scopes: str) -> AccessToken:
        source = self._google if scopes else self._secret
        if source is None:
            raise WorkloadIdentityError
        return await source.get_token(*scopes)

    async def close(self) -> None:
        for source in (self._google, self._secret):
            if source is not None:
                await source.close()


def bearer(provider: TokenProvider) -> Callable[[], Any]:
    """``async () -> str``: the shape of the Databricks executor's token source."""

    async def token() -> str:
        return (await provider.get_token()).token.get_secret_value()

    return token
