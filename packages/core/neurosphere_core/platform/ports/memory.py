"""In-memory reference implementations of the new ports (unit tests, local runs)."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence

from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from pydantic import SecretStr

from neurosphere_core.cloud.settings import Settings
from neurosphere_core.errors.taxonomy import NotFoundError
from neurosphere_core.payload.wire import HubMessage
from neurosphere_core.platform.ports.telemetry import TelemetryExporters
from neurosphere_core.platform.ports.tokens import AccessToken

__all__ = [
    "InMemoryEventPublisher",
    "InMemorySecretReader",
    "InMemoryTelemetryExporterFactory",
    "InMemoryTokenProvider",
]


class InMemoryEventPublisher:
    """Records ``(partition_key, message)`` pairs in publish order."""

    def __init__(self) -> None:
        self.published: list[tuple[str, HubMessage]] = []

    async def publish(self, messages: Sequence[HubMessage]) -> None:
        self.published.extend((m.partition_key(), m) for m in messages)


class InMemorySecretReader:
    """Dict-backed reader keyed by reference JSON; an unknown reference raises ``NotFoundError``."""

    def __init__(self, secrets: Mapping[str, str] | None = None) -> None:
        self._secrets = dict(secrets or {})

    @staticmethod
    def key_for(reference: CredentialReference) -> str:
        return reference.model_dump_json()

    def put(self, reference: CredentialReference, value: str) -> None:
        self._secrets[self.key_for(reference)] = value

    async def read(self, reference: CredentialReference) -> SecretStr:
        try:
            return SecretStr(self._secrets[self.key_for(reference)])
        except KeyError:
            raise NotFoundError("secret reference not found", reason="secret_not_found") from None


class InMemoryTokenProvider:
    """Mints a token per scope set and re-mints once within ``skew_seconds`` of expiry."""

    def __init__(
        self,
        *,
        lifetime_seconds: int = 3600,
        skew_seconds: int = 300,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._lifetime = lifetime_seconds
        self._skew = skew_seconds
        self._clock = clock
        self._cache: dict[tuple[str, ...], AccessToken] = {}
        self.mint_count = 0
        self.closed = False

    async def get_token(self, *scopes: str) -> AccessToken:
        cached = self._cache.get(scopes)
        now = int(self._clock())
        if cached is not None and cached.expires_on - self._skew > now:
            return cached
        self.mint_count += 1
        token = AccessToken(
            token=SecretStr(f"in-memory-token-{self.mint_count}"),
            expires_on=now + self._lifetime,
        )
        self._cache[scopes] = token
        return token

    async def close(self) -> None:
        self.closed = True


class InMemoryTelemetryExporterFactory:
    """Returns empty exporters (no network, nothing exported)."""

    def __call__(self, settings: Settings) -> TelemetryExporters | None:
        return TelemetryExporters()
