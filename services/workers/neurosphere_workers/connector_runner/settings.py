"""``NS_WORKER_CONNECTOR_RUNNER_*``: scheduling bounds of the generic connector runner (PRP-117)."""

from __future__ import annotations

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = ["RunnerSettings"]


class RunnerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NS_WORKER_CONNECTOR_RUNNER_", frozen=True, extra="ignore"
    )

    #: How often the role looks for due configs, in seconds.
    tick_seconds: float = Field(default=15.0, gt=0, le=3600)
    #: Upper bound of the random delay added to each interval, as a percent of it.
    jitter_percent: int = Field(default=10, ge=0, le=100)
    #: Connector runs in flight at once.
    max_concurrency: int = Field(default=4, ge=1, le=64)
    #: Lease lifetime; it is renewed every third of it while a run is in flight.
    lease_seconds: int = Field(default=120, ge=3, le=3600)
    #: A single run is cancelled after this long (not an env var of the PRP: a bound, not a knob).
    run_timeout_seconds: float = Field(default=300.0, gt=0, le=3600)
    #: Backoff after consecutive failures: base * 2**n, capped.
    backoff_base_seconds: float = Field(default=30.0, gt=0, le=3600)
    backoff_cap_seconds: float = Field(default=3600.0, gt=0, le=86400)

    @model_validator(mode="after")
    def _ordered(self) -> RunnerSettings:
        if self.backoff_cap_seconds < self.backoff_base_seconds:
            raise ValueError("backoff cap is below the base")
        return self
