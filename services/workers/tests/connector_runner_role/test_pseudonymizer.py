"""Pseudonymizer: HMAC-SHA256 with a per-config salt, catalog ``person`` id form, fail closed."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from neurosphere_connector import RunContext, RunResult
from neurosphere_contracts.catalog.v1.person import Person
from neurosphere_core.errors import CapabilityUnavailableError
from neurosphere_workers.connector_runner.pseudonym import (
    HmacPseudonymizer,
    UnavailablePseudonymizer,
    salt_from_secret,
)

from .connector_runner_support import CUSTOMER, World, make_config, make_descriptor, run_once

SALT_A = b"salt-a-0123456789-abcdef"
SALT_B = b"salt-b-0123456789-abcdef"
SALT_URI = "https://vault-demo.vault.azure.net/secrets/pseudo-salt"
_PERSON_ID = re.compile(
    r"^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:person:psn_[a-z0-9]{16,64}$"
)


def _make(salt: bytes = SALT_A) -> HmacPseudonymizer:
    return HmacPseudonymizer(
        salt=salt, cloud="commercial", customer_id=CUSTOMER, source="entra_identity"
    )


def test_output_is_a_catalog_person_id_and_is_stable() -> None:
    pseudo = _make()
    first = pseudo("vendor-user-1")
    assert _PERSON_ID.fullmatch(first)
    assert pseudo("vendor-user-1") == first
    assert pseudo("  vendor-user-1 ") == first
    assert pseudo("vendor-user-2") != first
    assert "vendor-user-1" not in first


def test_output_validates_as_a_catalog_person() -> None:
    schemas = (
        Path(__file__).resolve().parents[4] / "packages/contracts/schemas/catalog/v1/examples/valid"
    )
    raw = json.loads((schemas / "person.minimal-and-typical.json").read_text("utf-8"))
    person_id = _make()("vendor-user-1")
    raw.update(id=person_id, customer_id=CUSTOMER, principal_pseudonym=person_id.rsplit(":", 1)[1])
    Person.model_validate(raw)


def test_the_salt_changes_the_pseudonym() -> None:
    assert _make(SALT_A)("u") != _make(SALT_B)("u")


@pytest.mark.parametrize("value", [None, "", "short", "x" * 15])
def test_empty_or_short_salts_are_refused(value: str | None) -> None:
    assert salt_from_secret(value) is None
    with pytest.raises(CapabilityUnavailableError) as caught:
        HmacPseudonymizer(
            salt=(value or "").encode(), cloud="commercial", customer_id="a", source="s"
        )
    assert caught.value.reason == "connector_salt_unavailable"


def test_a_sixteen_byte_salt_is_accepted() -> None:
    assert salt_from_secret("x" * 16) == b"x" * 16


def test_an_empty_vendor_id_is_refused() -> None:
    with pytest.raises(ValueError, match="empty"):
        _make()("   ")


def test_unavailable_pseudonymizer_fails_closed() -> None:
    with pytest.raises(CapabilityUnavailableError) as caught:
        UnavailablePseudonymizer()("u")
    assert caught.value.reason == "connector_salt_unavailable"


async def _run_with(world: World, config_id: str, settings: dict[str, object]) -> str:
    seen: list[str] = []

    async def collect(ctx: RunContext) -> RunResult:
        seen.append(ctx.pseudonymize("vendor-user-1"))
        return RunResult()

    runner = world.runner(
        [make_descriptor(collect=collect)], [make_config(connector_id=config_id, settings=settings)]
    )
    await run_once(runner)
    status = await world.statuses.get(CUSTOMER, config_id)
    assert status is not None
    if status.reason is not None:
        assert status.reason == "connector_salt_unavailable"
        return status.reason
    return seen[0]


async def test_runner_builds_the_pseudonymizer_from_the_configured_salt_secret() -> None:
    world = World()
    world.reader.values[SALT_URI] = SALT_A.decode()
    got = await _run_with(world, "cfg-a", {"pseudonym_salt_uri": SALT_URI})
    assert _PERSON_ID.fullmatch(got)
    assert got == _make()("vendor-user-1").replace("entra_identity", "m365_copilot")


async def test_runner_without_a_salt_fails_the_connector_closed() -> None:
    assert await _run_with(World(), "cfg-a", {}) == "connector_salt_unavailable"


async def test_runner_with_a_short_or_unreadable_salt_fails_closed() -> None:
    world = World()
    world.reader.values[SALT_URI] = "tooshort"
    assert await _run_with(world, "cfg-a", {"pseudonym_salt_uri": SALT_URI}) == (
        "connector_salt_unavailable"
    )
    assert await _run_with(World(), "cfg-b", {"pseudonym_salt_uri": SALT_URI}) == (
        "connector_salt_unavailable"
    )
