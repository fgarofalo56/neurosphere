"""PRP-133 AC "Credential": reference only; a rejected credential is ``credential_rejected``
with no response text, and the token never reaches an error, a log line or a result."""

from __future__ import annotations

import logging

import pytest
from neurosphere_connector_github_issues import build_github_issues_connector
from neurosphere_core.errors import DependencyTransientError, ForbiddenError, NeuroSphereError

from .gi_fakes import TOKEN_VALUE, FakeGitHub, StaticReader, connector, plan, request_for, target


async def test_401_is_credential_rejected_without_body_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    fake = FakeGitHub(fail_status=401)
    reader = StaticReader()
    c = connector(fake, reader)
    with pytest.raises(ForbiddenError) as caught:
        await c.apply(request_for(plan()))
    error = caught.value
    assert error.reason == "credential_rejected"
    text = str(error) + repr(error) + error.to_problem_details("c").model_dump_json()
    assert "Bad credentials" not in text
    assert TOKEN_VALUE not in text and TOKEN_VALUE not in caplog.text
    # The cached value was dropped: the next call reads the (possibly rotated) secret again.
    before = reader.reads
    with pytest.raises(ForbiddenError):
        await c.apply(request_for(plan()))
    assert reader.reads > before


@pytest.mark.parametrize(
    ("status", "headers"),
    [(429, {}), (403, {"retry-after": "30"}), (403, {"x-ratelimit-remaining": "0"})],
)
async def test_rate_limits_are_retryable(status: int, headers: dict[str, str]) -> None:
    c = connector(FakeGitHub(fail_status=status, fail_headers=headers))
    with pytest.raises(DependencyTransientError) as caught:
        await c.apply(request_for(plan()))
    assert caught.value.reason == "github_rate_limited"


async def test_plain_403_is_forbidden() -> None:
    c = connector(FakeGitHub(fail_status=403))
    with pytest.raises(ForbiddenError) as caught:
        await c.apply(request_for(plan()))
    assert caught.value.reason == "github_forbidden"


async def test_without_a_reader_nothing_is_sent() -> None:
    fake = FakeGitHub()
    c = build_github_issues_connector(target(), secret_reader=None, transport=fake.transport())
    request = request_for(plan())
    await c.dry_run(request)  # a dry run never needs the credential
    with pytest.raises(NeuroSphereError) as caught:
        await c.apply(request)
    assert caught.value.reason == "credential_resolution_failed"
    assert fake.calls == []


def test_manifest_carries_the_reference_never_a_value() -> None:
    manifest = connector(FakeGitHub()).manifest
    dumped = manifest.model_dump_json()
    assert TOKEN_VALUE not in dumped
    assert manifest.auth_mode == "vault_reference"
    assert [ref.name for ref in manifest.credential_refs] == ["github_token"]
