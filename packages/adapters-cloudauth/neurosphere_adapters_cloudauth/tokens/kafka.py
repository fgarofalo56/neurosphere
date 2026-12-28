"""SASL/OAUTHBEARER tokens for the three brokers a deployment can sign in to without a password.

aiokafka asks its provider for a token on every new connection and sends it as is, so all three
mechanisms work through ``KAFKA_AUTH`` (``platform.auth_hooks``). Sources, read 2026-12-28:

* Amazon MSK IAM: the presigned ``kafka-cluster:Connect`` URL in base64url, the format of AWS's own
  signer (https://github.com/aws/aws-msk-iam-sasl-signer-python, ``MSKAuthTokenProvider.py``);
* Google Managed Kafka: ``header.claims.access token`` in base64url, the format of Google's own
  provider (https://github.com/googleapis/managedkafka, ``kafka_gcp_credentials_server.py``);
* any broker on Kubernetes that trusts the cluster's issuer: the projected service-account token
  with audience ``kafka``.

The token goes to whichever broker the client connects to, so the bootstrap servers must be hosts
of the provider. MSK hosts end in ``.kafka.<region>.amazonaws.com`` or
``.kafka-serverless.<region>.amazonaws.com``. Google documents that its bootstrap format may
differ between clusters; only ``.managedkafka.<project>.cloud.goog`` is accepted (UNVERIFIED for a
real cluster) and any other host is refused.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Final, Protocol

from neurosphere_core.platform.ports.tokens import AccessToken
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.errors import (
    SETTINGS_INVALID,
    WorkloadIdentityError,
    config_error,
    contained,
)
from neurosphere_adapters_cloudauth.regions import AWS_REGIONS
from neurosphere_adapters_cloudauth.tokens.cache import TokenCache
from neurosphere_adapters_cloudauth.tokens.metadata import CLOUD_PLATFORM, GkeIdentity
from neurosphere_adapters_cloudauth.tokens.projected import ProjectedToken

if TYPE_CHECKING:
    from botocore.credentials import Credentials

__all__ = [
    "BrokerToken",
    "ManagedKafkaToken",
    "MskToken",
    "ProjectedKafkaToken",
    "check_brokers",
]

MSK_TOKEN_SECONDS: Final = 900


class BrokerToken(Protocol):
    async def token(self) -> str: ...

    async def close(self) -> None: ...


def _b64url(value: str | bytes) -> str:
    raw = value.encode() if isinstance(value, str) else value
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def check_brokers(environ: Mapping[str, str], suffixes: tuple[str, ...]) -> None:
    """Every ``NS_KAFKA_BOOTSTRAP_SERVERS`` host ends in one of ``suffixes`` (leading dot)."""
    values = {k.upper(): v for k, v in environ.items()}
    hosts = [
        server.strip().rsplit(":", 1)[0].lower()
        for server in values.get("NS_KAFKA_BOOTSTRAP_SERVERS", "").split(",")
        if server.strip()
    ]
    if not hosts or not suffixes or not all(host.endswith(suffixes) for host in hosts):
        raise config_error(
            SETTINGS_INVALID,
            "NS_KAFKA_BOOTSTRAP_SERVERS",
            "must name brokers of the configured provider, region and project",
        )


class MskToken:
    def __init__(
        self,
        credentials: Credentials,
        *,
        region: str,
        role: str,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if region not in AWS_REGIONS:
            raise config_error(SETTINGS_INVALID, "NS_SECRETS_AWS_REGION", "must be an AWS region")
        self._credentials, self._region, self._role = credentials, region, role
        self._clock = clock
        self._cache = TokenCache(clock=clock)

    @staticmethod
    def broker_suffixes(region: str) -> tuple[str, ...]:
        return (f".kafka.{region}.amazonaws.com", f".kafka-serverless.{region}.amazonaws.com")

    def _sign(self) -> AccessToken:
        from neurosphere_adapters_cloudauth.tokens.aws import presigned_query

        made = int(self._clock())
        signed = presigned_query(
            f"https://kafka.{self._region}.amazonaws.com/?Action=kafka-cluster%3AConnect",
            service="kafka-cluster",
            region=self._region,
            credentials=self._credentials,
            expires=MSK_TOKEN_SECONDS,
        )
        # AWS's signer adds the user agent after signing.
        text = _b64url(f"{signed}&User-Agent=neurosphere")
        return AccessToken(token=SecretStr(text), expires_on=made + MSK_TOKEN_SECONDS)

    async def _fetch(self) -> AccessToken:
        return await contained(
            asyncio.to_thread(self._sign), WorkloadIdentityError, WorkloadIdentityError
        )

    async def token(self) -> str:
        held = await self._cache.get((self._role, self._region), self._fetch)
        return held.token.get_secret_value()

    async def close(self) -> None:
        self._cache.clear()


class ManagedKafkaToken:
    def __init__(self, identity: GkeIdentity, *, clock: Callable[[], float] = time.time) -> None:
        self._identity = identity
        self._clock = clock
        self._cache = TokenCache(clock=clock)

    @staticmethod
    def broker_suffixes(projects: frozenset[str]) -> tuple[str, ...]:
        return tuple(f".managedkafka.{project}.cloud.goog" for project in sorted(projects))

    async def _fetch(self) -> AccessToken:
        return await asyncio.to_thread(self._identity.fetch, CLOUD_PLATFORM)

    async def token(self) -> str:
        access = await self._cache.get(self._identity.subject, self._fetch)
        claims = {
            "exp": access.expires_on,
            "iss": "Google",
            "iat": int(self._clock()),
            "sub": self._identity.subject,
        }
        parts = (
            json.dumps({"typ": "JWT", "alg": "GOOG_OAUTH2_TOKEN"}),
            json.dumps(claims),
            access.token.get_secret_value(),
        )
        return ".".join(_b64url(part) for part in parts)

    async def close(self) -> None:
        self._cache.clear()


class ProjectedKafkaToken:
    """No cache: the kubelet keeps the file fresh."""

    def __init__(self, source: ProjectedToken) -> None:
        self._source = source

    async def token(self) -> str:
        access = await asyncio.to_thread(self._source.read)
        return access.token.get_secret_value()

    async def close(self) -> None:
        return None
