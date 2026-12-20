"""Settings of the ``attestation`` role (``NS_ATTESTATION_*``, PRP-130 item 4).

* ``NS_ATTESTATION_INTERVAL_SECONDS`` (900): seconds between ticks.
* ``NS_ATTESTATION_SUBJECT_BUDGET`` (2000): obligations and subjects one tick may examine.
* ``NS_ATTESTATION_TIME_BUDGET_SECONDS`` (120): seconds one tick may take.

A tick that hits a budget stops with a reason code (never a crash) and the next tick continues:
every write is idempotent. An unknown ``NS_ATTESTATION_*`` name or an invalid value refuses to
start the role with a machine reason, so a mistyped budget never silently runs on the default.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Final

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from neurosphere_workers.runtime.roles import RoleConfigError

__all__ = [
    "ENV_PREFIX",
    "SETTING_INVALID",
    "SETTING_UNKNOWN",
    "AttestationSettings",
    "load_attestation_settings",
]

ENV_PREFIX: Final = "NS_ATTESTATION_"
SETTING_UNKNOWN: Final = "attestation_setting_unknown"
SETTING_INVALID: Final = "attestation_setting_invalid"


class AttestationSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix=ENV_PREFIX, frozen=True, extra="ignore")

    interval_seconds: float = Field(default=900.0, ge=30.0, le=86400.0)
    subject_budget: int = Field(default=2000, ge=1, le=100_000)
    time_budget_seconds: float = Field(default=120.0, ge=1.0, le=3600.0)


_KNOWN: Final = frozenset(ENV_PREFIX + n.upper() for n in AttestationSettings.model_fields)


def load_attestation_settings(environ: Mapping[str, str] | None = None) -> AttestationSettings:
    env = os.environ if environ is None else environ
    if [n for n in env if n.upper().startswith(ENV_PREFIX) and n.upper() not in _KNOWN]:
        raise RoleConfigError(SETTING_UNKNOWN)
    try:
        if environ is None:
            return AttestationSettings()
        values = {
            n.upper().removeprefix(ENV_PREFIX).lower(): v
            for n, v in environ.items()
            if n.upper() in _KNOWN
        }
        return AttestationSettings.model_validate(values)
    except ValidationError:
        raise RoleConfigError(SETTING_INVALID) from None
