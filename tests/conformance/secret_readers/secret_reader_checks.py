"""The contract every secret reader keeps, as checks over a :class:`ReaderCase` (PRP-94).

A case opens a reader over a fake provider and says what it was asked. ``CHECKS`` is the whole
contract; a broken reader must fail at least one of them (``test_secret_readers_broken.py``).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest
from cloudauth_support import CANARY, error_text, no_chain  # pyright: ignore[reportMissingImports]
from neurosphere_adapters_cloudauth.errors import SecretReaderUnavailableError
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference

__all__ = ["CHECKS", "ReaderCase"]


@dataclass
class ReaderCase:
    """One reader and its provider."""

    #: Opens the reader; the provider's current value is ``value``.
    open: Callable[[ReaderCase], Any]
    good: Mapping[str, str]
    #: References the deployment does not own, each valid in form.
    foreign: tuple[Mapping[str, str], ...]
    #: Provider failures by name; ``mode`` selects one.
    failures: tuple[str, ...]
    value: str = CANARY + "-value"
    mode: str = "ok"
    #: One entry per request, token request or file read the provider saw.
    calls: list[str] = field(default_factory=list)


def _reference(members: Mapping[str, str]) -> CredentialReference:
    return CredentialReference.model_validate(members)


def _leaks(case: ReaderCase, members: Mapping[str, str], text: str) -> list[str]:
    """Parts of the reference or the value that appear in ``text``."""
    found = [part for part in (CANARY, case.value) if part and part in text]
    for name, part in members.items():
        if name != "kind" and len(part) > 5 and part in text:
            found.append(name)
    return found


async def _refused(
    case: ReaderCase, members: Mapping[str, str], reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    reader = case.open(case)
    try:
        await reader.read(_reference(members))
    except Exception as exc:
        error = exc
    else:
        pytest.fail("the reader returned a value")
    assert type(error) is SecretReaderUnavailableError
    assert error.reason == reason
    assert no_chain(error)
    problem = json.dumps(error.to_problem_details("corr-1").model_dump(mode="json"))
    seen = "\n".join((error_text(error), problem, caplog.text, repr(reader)))
    assert _leaks(case, members, seen) == []


async def returns_the_value_wrapped(case: ReaderCase, caplog: pytest.LogCaptureFixture) -> None:
    reader = case.open(case)
    secret = await reader.read(_reference(case.good))
    assert secret.get_secret_value() == case.value
    assert case.calls
    assert _leaks(case, case.good, "\n".join((repr(secret), str(secret), caplog.text))) == []


async def refuses_what_the_deployment_does_not_own(
    case: ReaderCase, caplog: pytest.LogCaptureFixture
) -> None:
    for members in case.foreign:
        await _refused(case, members, "credential_reference_invalid", caplog)
        assert case.calls == [], "something was asked before the reference was refused"


async def refuses_another_kind(case: ReaderCase, caplog: pytest.LogCaptureFixture) -> None:
    other = {
        "kind": "key_vault_secret",
        "secret_uri": "https://ns-kv-prod.vault.azure.net/secrets/producer-key",
    }
    await _refused(case, other, "credential_reference_invalid", caplog)
    assert case.calls == []


async def every_failure_has_one_reason(case: ReaderCase, caplog: pytest.LogCaptureFixture) -> None:
    for mode in case.failures:
        case.mode = mode
        await _refused(case, case.good, "credential_unavailable", caplog)


async def an_unusable_value_is_a_failure(
    case: ReaderCase, caplog: pytest.LogCaptureFixture
) -> None:
    for value in ("", CANARY * 4000):
        case.value = value
        await _refused(case, case.good, "credential_unavailable", caplog)


async def a_rotated_value_is_read_next(case: ReaderCase, caplog: pytest.LogCaptureFixture) -> None:
    reader = case.open(case)
    first = await reader.read(_reference(case.good))
    case.value = CANARY + "-rotated"
    second = await reader.read(_reference(case.good))
    assert first.get_secret_value() != second.get_secret_value() == case.value


Check = Callable[[ReaderCase, pytest.LogCaptureFixture], Awaitable[None]]
CHECKS: tuple[Check, ...] = (
    returns_the_value_wrapped,
    refuses_what_the_deployment_does_not_own,
    refuses_another_kind,
    every_failure_has_one_reason,
    an_unusable_value_is_a_failure,
    a_rotated_value_is_read_next,
)

logging.getLogger("httpx")  # so that ``caplog`` can be set on it before the first request
