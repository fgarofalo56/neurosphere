"""Settings for the ``gateway_poll`` role (``NS_GATEWAY_POLL_*`` plus ``NS_API_BASE_URL``).

The producer secret is read from ``NS_GATEWAY_POLL_PRODUCER_SECRET`` (a vault reference in
production). It is held as a ``SecretStr`` so it never prints in a repr or a log line.
"""

from __future__ import annotations

import re
from typing import Any, Final

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = ["CAPTURE_ENABLED_ENV", "DEFAULT_PRODUCER_ID", "DEFAULT_SOURCE_ID", "GatewayPollSettings"]

#: The one variable that switches gateway content capture on. It is the field's alias, and the
#: only environment value a poller configured on the admin connector page reads (PRP-111 D12).
CAPTURE_ENABLED_ENV: Final = "NS_GATEWAY_POLL_CAPTURE_ENABLED"

DEFAULT_PRODUCER_ID = "apim-gateway-poll"
#: The ``source_id`` stamped on every polled event; it must be a key of the producer's ``sources``.
DEFAULT_SOURCE_ID = "apim-gateway-poll"
_GUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")


class GatewayPollSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NS_GATEWAY_POLL_", frozen=True, extra="ignore", populate_by_name=True
    )

    #: Seconds between polls of the registered gateways.
    interval_seconds: float = Field(default=900.0, gt=0)
    #: Longest span of logs one poll covers (bounds the connector window).
    window_seconds: int = Field(default=3600, gt=0)
    #: How far back the first poll of a gateway reaches.
    lookback_seconds: int = Field(default=86400, gt=0)
    #: Same opt-in as the connector: Government is configuration-only and unverified.
    allow_unverified_government: bool = False
    #: Comma list of domain ids whose registrations this worker polls (required).
    domain_ids: str | None = None
    producer_id: str = Field(default=DEFAULT_PRODUCER_ID, min_length=1, max_length=128)
    source_id: str = Field(default=DEFAULT_SOURCE_ID, min_length=1, max_length=128)
    producer_secret: SecretStr | None = None
    api_base_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices("NS_API_BASE_URL", "NS_GATEWAY_POLL_API_BASE_URL"),
    )
    #: Events per ingest request.
    batch_size: int = Field(default=100, ge=1, le=500)

    #: Operator switch for message content (PRP-111). Content is read only when this is true
    #: AND the edge says an approved capture policy covers the source and domain.
    capture_enabled: bool = Field(default=False, validation_alias=CAPTURE_ENABLED_ENV)
    #: Content posts per second, across every gateway of a tick: half the edge's default
    #: per-producer rate (20 per second), so telemetry batches keep room in the same bucket.
    capture_posts_per_second: float = Field(default=10.0, gt=0, le=20)
    #: Seconds of a tick spent sending content, across every gateway; after it the remaining
    #: exchanges are sent as metadata only.
    capture_tick_deadline_seconds: float = Field(default=120.0, gt=0, le=900)
    #: One content post may take this long (well below the HTTP client's 30 s) before it is
    #: abandoned and its event sent as metadata only.
    capture_post_timeout_seconds: float = Field(default=10.0, gt=0, le=30)
    #: An exchange whose gateway row is this close to either end of the polled window may have a
    #: message chunk outside it, so its parts are sent as truncated.
    capture_edge_margin_seconds: int = Field(default=60, ge=0, le=900)

    #: Optional App Insights application id (a GUID, not a secret) enabling the best-effort
    #: customMetrics poll that attributes a cost center. Unset means no metrics poll.
    metrics_app_id: str | None = None

    @field_validator("domain_ids", "api_base_url", "metrics_app_id", mode="before")
    @classmethod
    def _blank(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("metrics_app_id")
    @classmethod
    def _guid(cls, value: str | None) -> str | None:
        if value is not None and _GUID.fullmatch(value) is None:
            raise ValueError("metrics_app_id must be a GUID")
        return value

    @property
    def unconfigured(self) -> bool:
        """True when neither a domain list nor a producer secret is set.

        The role is part of ``all``, so a deployment with no gateway polling configured must start
        it as a harmless no-op instead of failing. Any partial configuration (domains without a
        secret, or the reverse) is an operator error and is still refused by the factory.
        """
        return not self.domains and self.producer_secret is None

    @property
    def domains(self) -> tuple[str, ...]:
        raw = self.domain_ids or ""
        return tuple(dict.fromkeys(part.strip() for part in raw.split(",") if part.strip()))
