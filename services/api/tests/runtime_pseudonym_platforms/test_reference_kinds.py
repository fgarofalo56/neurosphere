"""The pseudonym key off Azure (PRP-94): read by the platform's secret reader and by nothing else.

The API and the workers resolve it here side by side, through the installed entry points, because
a different key on one side makes every principal unknown.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from neurosphere_adapters_cloudauth import settings as cloudauth_settings
from neurosphere_api.runtime import AuthSettings, resolve_pseudonym_key
from neurosphere_core.auth.scope import PseudonymKey
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.platform.secret_refs import reference_from_text
from neurosphere_workers.runtime import identity
from neurosphere_workers.runtime.roles import RoleConfigError
from neurosphere_workers.runtime.settings import AuthSettings as WorkerAuthSettings

CANARY = "zcanaryz" + uuid.uuid4().hex
MESSAGE = b"tenant:object"
REFERENCE = "kubernetes:principal-pseudonym/hmac"
PLATFORMS = ("aws", "gcp", "kubernetes")


@pytest.fixture
def mounted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A production environment with one mounted Secret that holds the key."""
    root = tmp_path / "mounts"
    (root / "principal-pseudonym").mkdir(parents=True)
    (root / "principal-pseudonym" / "hmac").write_text(CANARY, encoding="utf-8")
    # The setting takes POSIX paths only; the directory of this test may be a Windows one.
    monkeypatch.setattr(cloudauth_settings, "_mount_roots", lambda _values: (str(root),))
    monkeypatch.setenv("NS_ENV", "prod")
    monkeypatch.setenv("NS_CLOUD", "commercial")
    monkeypatch.delenv("NS_AUTH_PSEUDONYM_KEY", raising=False)
    monkeypatch.setenv("NS_AUTH_PSEUDONYM_KEY_REFERENCE", REFERENCE)
    return root


def _api() -> PseudonymKey:
    return resolve_pseudonym_key(AuthSettings(), env="prod")


def _worker() -> PseudonymKey:
    return identity.resolve_pseudonym_key(WorkerAuthSettings(), env="prod")


def _reason(resolve: Callable[[], PseudonymKey]) -> str:
    with pytest.raises((InvalidSchemaError, RoleConfigError)) as caught:
        resolve()
    error = caught.value
    rendered = f"{error} {error!r} {vars(error)}"
    assert CANARY not in rendered and REFERENCE not in rendered
    return str(getattr(error, "reason", None))


@pytest.mark.parametrize("platform", PLATFORMS)
def test_both_sides_read_the_same_key(
    platform: str, mounted: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("NS_PLATFORM", platform)
    caplog.set_level("DEBUG")
    ours, theirs = _api(), _worker()
    assert ours.digest(MESSAGE) == theirs.digest(MESSAGE)
    assert ours.digest(MESSAGE) == (
        PseudonymKey(CANARY.encode(), reference=REFERENCE, platform=platform).digest(MESSAGE)
    )
    assert REFERENCE not in repr(ours) and CANARY not in repr(ours) + caplog.text


async def test_the_key_is_read_while_an_event_loop_runs(
    mounted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NS_PLATFORM", "kubernetes")
    await asyncio.sleep(0)
    assert _worker().digest(MESSAGE) == _api().digest(MESSAGE)


@pytest.mark.parametrize("resolve", [_api, _worker])
@pytest.mark.parametrize("platform", PLATFORMS)
def test_there_is_no_other_source(
    platform: str,
    resolve: Callable[[], PseudonymKey],
    mounted: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_PLATFORM", platform)
    key = mounted / "principal-pseudonym" / "hmac"
    # A value in the environment is refused, even with a good reference beside it.
    monkeypatch.setenv("NS_AUTH_PSEUDONYM_KEY", CANARY)
    assert _reason(resolve) == "static_credential_refused"
    monkeypatch.delenv("NS_AUTH_PSEUDONYM_KEY")
    key.write_text("too-short", encoding="utf-8")
    assert _reason(resolve) == "pseudonym_key_invalid"
    key.unlink()
    assert _reason(resolve) == "pseudonym_key_unavailable"
    # A Key Vault reference, one of another platform, and none at all.
    monkeypatch.setenv("NS_AUTH_PSEUDONYM_KEY_REFERENCE", "https://ns-kv.vault.azure.net/secrets/k")
    assert _reason(resolve) == "pseudonym_key_invalid"
    monkeypatch.setenv("NS_AUTH_PSEUDONYM_KEY_REFERENCE", "vault:secret#ns/key")
    assert _reason(resolve) == "pseudonym_key_invalid"
    monkeypatch.delenv("NS_AUTH_PSEUDONYM_KEY_REFERENCE")
    assert _reason(resolve) == "pseudonym_key_reference_missing"


@pytest.mark.parametrize("resolve", [_api, _worker])
def test_a_refused_static_credential_stops_the_reader(
    resolve: Callable[[], PseudonymKey], mounted: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NS_PLATFORM", "aws")
    monkeypatch.setenv("NS_POSTGRES_PASSWORD", CANARY)
    assert _reason(resolve) == "static_credential_refused"


@pytest.mark.parametrize("platform", PLATFORMS)
def test_a_local_run_keeps_the_public_development_key(
    platform: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("NS_PLATFORM", raising=False)
    azure = resolve_pseudonym_key(AuthSettings(), env="local").digest(MESSAGE)
    monkeypatch.setenv("NS_PLATFORM", platform)
    assert resolve_pseudonym_key(AuthSettings(), env="local").digest(MESSAGE) == azure
    assert identity.resolve_pseudonym_key(WorkerAuthSettings(), env="local").digest(MESSAGE) == (
        azure
    )


@pytest.mark.parametrize(
    ("platform", "text", "accepted"),
    [
        ("aws", "arn:aws:secretsmanager:eu-west-1:123456789012:secret:ns/key-a1b2c3", True),
        ("gcp", "projects/acme-prod-1/secrets/key/versions/3", True),
        ("kubernetes", "vault:secret#neurosphere/auth#key", True),
        ("azure", "https://ns-kv.vault.azure.net/secrets/key", True),
        ("gcp", "arn:aws:secretsmanager:eu-west-1:123456789012:secret:ns/key-a1b2c3", False),
        ("aws", "arn:aws-us-gov:secretsmanager:us-gov-west-1:123456789012:secret:k-a1b2c3", False),
        ("kubernetes", "projects/acme-prod-1/secrets/key/versions/3", False),
        ("azure", "kubernetes:auth/key", False),
        ("kubernetes", "kubernetes:auth/../key", False),
        ("kubernetes", "kubernetes:Auth/key", False),
        ("kubernetes", "vault:secret#../sys#key", False),
        ("kubernetes", "file:/etc/passwd", False),
        ("kubernetes", "", False),
        ("kubernetes", "kubernetes:a/" + "k" * 2000, False),
    ],
)
def test_the_text_form_of_a_reference(platform: str, text: str, accepted: bool) -> None:
    if accepted:
        assert reference_from_text(text, platform=platform).kind
        PseudonymKey(b"k" * 32, reference=text, platform=platform)
        return
    with pytest.raises(InvalidSchemaError) as caught:
        reference_from_text(text, platform=platform)
    assert caught.value.reason == "credential_reference_invalid"
    assert not text or text not in f"{caught.value} {caught.value.errors}"
    with pytest.raises(ValueError, match="pseudonym key reference must"):
        PseudonymKey(b"k" * 32, reference=text, platform=platform)
