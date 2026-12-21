"""Approved-region policy for domain residency (PRP-83 item 1).

``NS_RESIDENCY_APPROVED_REGIONS`` is a comma-separated list of ARM region names the deployment may
hold domain data in. Unset (or blank) means no enforcement: behaviour is exactly as before this
setting existed. Set, it is enforced at domain creation and reported against existing domains.

Two refusal reasons, both stable codes:

* ``residency_region_wrong_cloud``: a Government domain names a region that is not ``usgov*`` or
  ``usdod*``, or a Commercial domain names one that is (data is never bridged across clouds);
* ``residency_region_not_approved``: the region is not in the approved set.

A value that is set but names no valid region (a typo, only punctuation) enforces an empty set, so
every region is refused: a mistake never switches enforcement off. Nothing here logs and no
message names the approved set.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = [
    "REASON_NOT_APPROVED",
    "REASON_WRONG_CLOUD",
    "ApprovedRegions",
    "ResidencySettings",
    "WithinPolicy",
    "region_cloud",
]

REASON_NOT_APPROVED: Final = "residency_region_not_approved"
REASON_WRONG_CLOUD: Final = "residency_region_wrong_cloud"
ENV_APPROVED_REGIONS: Final = "NS_RESIDENCY_APPROVED_REGIONS"

_REGION: Final = re.compile(r"^[a-z][a-z0-9]{1,31}$")
_GOVERNMENT_PREFIXES: Final = ("usgov", "usdod")

WithinPolicy = Literal["true", "false", "unknown"]


def region_cloud(region: str) -> Literal["commercial", "government"]:
    """The cloud a region name belongs to by the contract's own rule."""
    return "government" if region.startswith(_GOVERNMENT_PREFIXES) else "commercial"


@dataclass(frozen=True, slots=True)
class ApprovedRegions:
    """The parsed policy. ``enforced`` is False when the setting was unset or blank."""

    enforced: bool = False
    regions: frozenset[str] = frozenset()
    #: Entries of the setting that were not valid region names (count only, never the text).
    invalid_entries: int = 0

    @classmethod
    def parse(cls, raw: str | None) -> ApprovedRegions:
        if raw is None or not raw.strip():
            return cls()
        valid: set[str] = set()
        invalid = 0
        for token in raw.split(","):
            region = token.strip().lower()
            if not region:
                continue
            if _REGION.fullmatch(region):
                valid.add(region)
            else:
                invalid += 1
        return cls(enforced=True, regions=frozenset(valid), invalid_entries=invalid)

    @classmethod
    def from_environ(cls, environ: Mapping[str, str] | None = None) -> ApprovedRegions:
        if environ is not None:
            return cls.parse(environ.get(ENV_APPROVED_REGIONS))
        return cls.parse(ResidencySettings().approved_regions)

    def check(self, cloud: str, region: str) -> str | None:
        """The refusal reason for ``region`` on ``cloud``, or ``None`` when allowed.

        Always allows when the policy is not enforced (today's behaviour).
        """
        if not self.enforced:
            return None
        if region_cloud(region) != cloud:
            return REASON_WRONG_CLOUD
        if region not in self.regions:
            return REASON_NOT_APPROVED
        return None

    def within(self, cloud: str, region: str) -> WithinPolicy:
        """``unknown`` while the policy is unset, else ``true`` or ``false``."""
        if not self.enforced:
            return "unknown"
        return "true" if self.check(cloud, region) is None else "false"


class ResidencySettings(BaseSettings):
    """``NS_RESIDENCY_*`` environment settings (read at process start)."""

    model_config = SettingsConfigDict(env_prefix="NS_RESIDENCY_", frozen=True, extra="ignore")

    approved_regions: str | None = None
