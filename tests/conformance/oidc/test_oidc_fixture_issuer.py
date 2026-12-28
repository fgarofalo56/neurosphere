"""PRP-93 item 5: the OIDC checks on tokens with the recorded Keycloak claim layout."""

from __future__ import annotations

import pytest
from oidc_conformance_support import CHECKS, FixtureIssuer, Harness


@pytest.mark.parametrize("name", sorted(CHECKS))
async def test_fixture_issuer(name: str) -> None:
    await CHECKS[name](Harness(FixtureIssuer()))
