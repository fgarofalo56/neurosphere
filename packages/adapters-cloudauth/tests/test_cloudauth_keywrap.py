"""AWS KMS, Google Cloud KMS and Vault transit behind the ``KeyWrapper`` protocol (GD-18)."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from cloudauth_support import (  # pyright: ignore[reportMissingImports]
    ACCOUNT,
    CANARY,
    PROJECT,
    REGION,
    AwsRecorder,
    capture_everything,
    eks,
    error_text,
    gke,
    no_chain,
    sts_answer,
    token_file,
)
from neurosphere_adapters_cloudauth.keywrap.aws_kms import AwsKmsKeyWrapper
from neurosphere_adapters_cloudauth.keywrap.base import BINDING, PlatformKeyWrapper
from neurosphere_adapters_cloudauth.keywrap.google_kms import GoogleKmsKeyWrapper
from neurosphere_adapters_cloudauth.keywrap.vault_transit import VaultTransitKeyWrapper
from neurosphere_adapters_cloudauth.vault import VaultSession
from neurosphere_core.crypto import EnvelopeError, KeyWrapper, open_envelope, seal

KEY_ID = "1234abcd-12ab-34cd-56ef-1234567890ab"
ARN = f"arn:aws:kms:{REGION}:{ACCOUNT}:key/{KEY_ID}"
NAME = f"projects/{PROJECT}/locations/europe-west1/keyRings/ns/cryptoKeys/content"
VAULT = "https://vault.example.test:8200"


def _swap(data: bytes) -> bytes:
    """What the fake key services do to a data key: reversible, and not the identity."""
    return bytes(b ^ 0x5A for b in data)


@dataclass
class Service:
    """A fake key service. ``mode`` selects a failure; ``calls`` counts key operations."""

    mode: str = "ok"
    calls: list[str] = field(default_factory=list)

    def kms(self, request: Any) -> tuple[int, str]:
        operation = request.headers["X-Amz-Target"].decode().split(".")[1]
        self.calls.append(operation)
        assert request.url == f"https://kms.{REGION}.amazonaws.com/"
        body = json.loads(request.body)
        assert body["KeyId"] == ARN and body["EncryptionContext"] == {"purpose": BINDING}
        if self.mode == "down":
            return 500, json.dumps({"__type": "KMSInternalException", "message": ARN + CANARY})
        if self.mode == "tampered":
            return 400, json.dumps({"__type": "InvalidCiphertextException", "message": CANARY})
        answered = ARN.replace(KEY_ID, KEY_ID[::-1]) if self.mode == "another_key" else ARN
        if operation == "Encrypt":
            blob = base64.b64encode(_swap(base64.b64decode(body["Plaintext"]))).decode()
            return 200, json.dumps({"KeyId": answered, "CiphertextBlob": blob})
        plain = base64.b64encode(_swap(base64.b64decode(body["CiphertextBlob"]))).decode()
        return 200, json.dumps({"KeyId": answered, "Plaintext": plain})

    def google(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "cloudkms.googleapis.com"
        name, operation = request.url.path.removeprefix("/v1/").split(":")
        self.calls.append(operation)
        body = json.loads(request.content)
        assert name == NAME
        assert base64.b64decode(body["additionalAuthenticatedData"]) == BINDING.encode()
        if self.mode in ("down", "tampered"):
            status = 503 if self.mode == "down" else 400
            return httpx.Response(status, json={"error": NAME + CANARY})
        if operation == "encrypt":
            value = base64.b64encode(_swap(base64.b64decode(body["plaintext"]))).decode()
            used = NAME + ("x" if self.mode == "another_key" else "") + "/cryptoKeyVersions/2"
            return httpx.Response(200, json={"name": used, "ciphertext": value})
        value = base64.b64encode(_swap(base64.b64decode(body["ciphertext"]))).decode()
        return httpx.Response(200, json={"plaintext": value})

    def vault(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith(VAULT + "/v1/")
        if request.url.path.endswith("/login"):
            granted = {"client_token": CANARY, "lease_duration": 3600}
            return httpx.Response(200, json={"auth": granted})
        _, _, mount, operation, key = request.url.path.split("/")
        self.calls.append(operation)
        assert (mount, key) == ("transit", "content")
        body = json.loads(request.content)
        assert base64.b64decode(body["associated_data"]) == BINDING.encode()
        if self.mode in ("down", "tampered"):
            status = 503 if self.mode == "down" else 400
            return httpx.Response(status, json={"errors": [CANARY]})
        if operation == "encrypt":
            value = base64.b64encode(_swap(base64.b64decode(body["plaintext"]))).decode()
            prefix = "other" if self.mode == "another_key" else "vault"
            return httpx.Response(200, json={"data": {"ciphertext": f"{prefix}:v3:{value}"}})
        raw = _swap(base64.b64decode(body["ciphertext"].rsplit(":", 1)[1]))
        return httpx.Response(200, json={"data": {"plaintext": base64.b64encode(raw).decode()}})


def _aws(service: Service, tmp_path: Path, key: str = ARN) -> PlatformKeyWrapper:
    recorder = AwsRecorder({"sts": sts_answer(), "kms": service.kms})
    return AwsKmsKeyWrapper(
        key,
        eks(tmp_path, recorder),
        accounts=frozenset({ACCOUNT}),
        region=REGION,
        client_factory=recorder,
    )


def _google(service: Service, tmp_path: Path, key: str = NAME) -> PlatformKeyWrapper:
    transport = httpx.MockTransport(service.google)
    return GoogleKmsKeyWrapper(key, gke(), projects=frozenset({PROJECT}), transport=transport)


def _vault(service: Service, tmp_path: Path, key: str = "transit/content") -> PlatformKeyWrapper:
    transport = httpx.MockTransport(service.vault)
    session = VaultSession(VAULT, "ns-api", token_file(tmp_path, "vault"), transport=transport)
    return VaultTransitKeyWrapper(key, session)


Build = Callable[..., PlatformKeyWrapper]
WRAPPERS: dict[str, Build] = {"aws": _aws, "gcp": _google, "vault": _vault}
every = pytest.mark.parametrize("build", list(WRAPPERS.values()), ids=list(WRAPPERS))


@every
async def test_a_sealed_blob_opens_again(build: Build, tmp_path: Path) -> None:
    service = Service()
    wrapper = build(service, tmp_path)
    assert isinstance(wrapper, KeyWrapper)
    envelope = await seal(b"prompt", b"aad", wrapper)
    assert wrapper.is_own(envelope.key_id)
    assert await open_envelope(envelope, b"aad", wrapper) == b"prompt"
    assert [c.lower() for c in service.calls] == ["encrypt", "decrypt"]


@every
@pytest.mark.parametrize("mode", ["down", "another_key"])
async def test_an_unavailable_key_service_stops_the_write(
    build: Build, mode: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    capture_everything(caplog)
    with pytest.raises(EnvelopeError) as caught:
        await build(Service(mode), tmp_path).wrap(CANARY.encode()[:32])
    assert caught.value.reason == "key_wrap_unavailable"
    assert no_chain(caught.value)
    seen = error_text(caught.value) + caplog.text
    assert CANARY[:32] not in seen and KEY_ID not in seen and NAME not in seen


@every
async def test_a_tampered_key_is_an_integrity_failure(build: Build, tmp_path: Path) -> None:
    service = Service()
    wrapper = build(service, tmp_path)
    wrapped = await wrapper.wrap(b"k" * 32)
    service.mode = "tampered"
    with pytest.raises(EnvelopeError) as caught:
        await wrapper.unwrap(wrapped)
    assert caught.value.reason == "content_integrity_failed" and no_chain(caught.value)


@every
async def test_a_key_that_is_not_the_configured_one_is_never_used(
    build: Build, tmp_path: Path
) -> None:
    service = Service()
    wrapper = build(service, tmp_path)
    wrapped = await wrapper.wrap(b"k" * 32)
    service.calls.clear()
    for other in (
        replace(wrapped, key_id=wrapped.key_id + "/x"),
        replace(wrapped, key_id="https://ns-kv.vault.azure.net/keys/content/" + "0" * 32),
        replace(wrapped, algorithm="RSA-OAEP-256"),
        replace(wrapped, value=b""),
    ):
        with pytest.raises(EnvelopeError) as caught:
            await wrapper.unwrap(other)
        assert caught.value.reason == "content_integrity_failed"
    assert service.calls == []


@pytest.mark.parametrize(
    ("build", "key"),
    [
        (_aws, ARN.replace(ACCOUNT, "999999999999")),
        (_aws, ARN.replace(REGION, "us-east-1")),
        (_aws, f"arn:aws:kms:{REGION}:{ACCOUNT}:alias/content"),
        (_aws, KEY_ID),
        (_google, NAME.replace(PROJECT, "someone-else")),
        (_google, NAME.replace("europe-west1", "mars-west1")),
        (_google, NAME + "/cryptoKeyVersions/1"),
        (_google, NAME + "/../../x"),
        (_vault, "content"),
        (_vault, "transit/../sys"),
        (_vault, "https://evil.test/transit/content"),
    ],
)
def test_a_key_outside_the_deployment_is_refused_before_any_call(
    build: Build, key: str, tmp_path: Path
) -> None:
    service = Service()
    with pytest.raises(EnvelopeError) as caught:
        build(service, tmp_path, key)
    assert caught.value.reason == "key_host_refused" and key not in error_text(caught.value)
    assert service.calls == []


class _KeepsThePlaintext(VaultTransitKeyWrapper):
    """A broken wrapper: it "falls back" to storing the data key itself."""

    async def encrypt(self, data_key: bytes) -> tuple[str, bytes]:
        return f"{self.key_id}:v1", data_key


async def test_the_round_trip_check_notices_a_plaintext_fallback(tmp_path: Path) -> None:
    transport = httpx.MockTransport(Service().vault)
    session = VaultSession(VAULT, "ns-api", token_file(tmp_path, "vault"), transport=transport)
    broken = _KeepsThePlaintext("transit/content", session)
    envelope = await seal(b"prompt", b"aad", broken)
    with pytest.raises(EnvelopeError):
        await open_envelope(envelope, b"aad", broken)
