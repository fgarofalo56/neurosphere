"""The suite must be able to fail: validators with one check removed are caught."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest
from neurosphere_core.auth.oidc import OidcValidator
from oidc_conformance_support import CHECKS, FixtureIssuer, Harness


class IgnoresIssuer(OidcValidator):
    def _check_issuer(self, payload: Mapping[str, Any]) -> None:
        return None


class IgnoresAudience(OidcValidator):
    def _audience(self, payload: Mapping[str, Any]) -> str:
        return "neurosphere-api"


@pytest.mark.parametrize(
    ("validator", "check"), [(IgnoresIssuer, "wrong_issuer"), (IgnoresAudience, "wrong_audience")]
)
async def test_a_broken_validator_fails(validator: type[OidcValidator], check: str) -> None:
    with pytest.raises(AssertionError, match=r"the token was accepted|refused with claim_mismatch"):
        await CHECKS[check](Harness(FixtureIssuer(), validator))
    await CHECKS["good_token"](Harness(FixtureIssuer(), validator))
