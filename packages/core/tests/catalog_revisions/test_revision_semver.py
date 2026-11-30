"""is_semver follows SemVer 2.0.0 and never accepts what the contract Semver type refuses."""

from __future__ import annotations

import pytest
from neurosphere_contracts.catalog.v1.common import Semver
from neurosphere_core.catalog.revisions import is_semver
from pydantic import ValidationError

VALID = [
    "0.0.0",
    "1.2.3",
    "10.20.30",
    "1.0.0-alpha",
    "1.0.0-alpha.1",
    "1.0.0-0.3.7",
    "1.0.0-x.7.z.92",
    "1.0.0-alpha+001",
    "1.0.0+20130313144700",
    "1.0.0-beta+exp.sha.5114f85",
    "1.0.0+21AF26D3-117B344092BD",
    "1.0.0-rc.1-x",
]
INVALID = [
    "",
    "1",
    "1.2",
    "1.2.3.4",
    "v1.2.3",
    "01.2.3",
    "1.02.3",
    "1.2.03",
    "-1.2.3",
    "1.2.3-",
    "1.2.3-01",
    "1.2.3-alpha..1",
    "1.2.3+",
    "1.2.3+build..1",
    "1.2.3 ",
    " 1.2.3",
    "1.2.3\n",
    "1.2.x",
    "latest",
    "1.2.3-alpha_1",
    chr(0x661) + ".2.3",  # Arabic-Indic digit one
    "1." + "9" * 130 + ".3",
]


@pytest.mark.parametrize("value", VALID)
def test_valid_semver(value: str) -> None:
    assert is_semver(value) is True
    Semver.model_validate(value)  # the contract agrees


@pytest.mark.parametrize("value", INVALID)
def test_invalid_semver(value: str) -> None:
    assert is_semver(value) is False


@pytest.mark.parametrize("value", INVALID)
def test_never_looser_than_the_contract(value: str) -> None:
    try:
        Semver.model_validate(value)
    except ValidationError:
        return
    assert is_semver(value) is False
