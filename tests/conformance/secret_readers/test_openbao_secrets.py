"""The Vault reader and the transit key wrapper against a real OpenBao server (PRP-94).

    python scripts/portable/run_conformance.py --backend secrets

The Kubernetes auth method asks a cluster to review the token, and there is no cluster here. So the
suite mounts OpenBao's ``jwt`` method at ``auth/kubernetes``: the request and the answer of a login
are the same, and the server really checks signature, issuer, audience and expiry. The Kubernetes
method itself stays an open gate.
"""

from __future__ import annotations

import base64
import json
import os
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from neurosphere_adapters_cloudauth.errors import SecretReaderUnavailableError
from neurosphere_adapters_cloudauth.keywrap.vault_transit import VaultTransitKeyWrapper
from neurosphere_adapters_cloudauth.readers.vault import VaultKvReader
from neurosphere_adapters_cloudauth.tokens.projected import ProjectedToken
from neurosphere_adapters_cloudauth.vault import VaultSession
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.crypto import EnvelopeError, open_envelope, seal

pytestmark = pytest.mark.portable

ADDRESS = "http://127.0.0.1:28200"
ROOT = {"X-Vault-Token": "local"}  # the fragment's development token
ISSUER = "https://kubernetes.example.test"
START = "docker compose -f infra/compose/portable/secrets.yml up -d --wait"


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


class Cluster:
    """Signs service-account tokens the way a cluster does, with a key made for this session."""

    def __init__(self) -> None:
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    @property
    def public_pem(self) -> str:
        spki = serialization.PublicFormat.SubjectPublicKeyInfo
        return self._key.public_key().public_bytes(serialization.Encoding.PEM, spki).decode()

    def token(self, **claims: Any) -> str:
        now = int(time.time())
        body = {
            "iss": ISSUER,
            "sub": "system:serviceaccount:neurosphere:ns-api",
            "aud": ["vault"],
            "iat": now,
            "nbf": now - 5,
            "exp": now + 600,
            **claims,
        }
        head = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        signed = f"{head}.{_b64(json.dumps(body).encode())}"
        signature = self._key.sign(signed.encode(), padding.PKCS1v15(), hashes.SHA256())
        return f"{signed}.{_b64(signature)}"


class Server:
    def __init__(self, client: httpx.Client, cluster: Cluster) -> None:
        self.client = client
        self.cluster = cluster

    def send(self, method: str, path: str, body: dict[str, Any] | None = None) -> None:
        response = self.client.request(method, f"/v1/{path}", json=body, headers=ROOT)
        assert response.status_code in (200, 204), f"{method} {path}: {response.status_code}"

    def put(self, path: str, **values: str) -> None:
        self.send("POST", f"secret/data/{path}", {"data": values})


@pytest.fixture(scope="module")
def server() -> Iterator[Server]:
    with httpx.Client(base_url=ADDRESS, timeout=10.0, trust_env=False) as client:
        try:
            reachable = client.get("/v1/sys/health").status_code == 200
        except httpx.TransportError:
            reachable = False
        if not reachable:
            message = f"no OpenBao at {ADDRESS}; start it with: {START}"
            if os.environ.get("NS_PORTABLE_SECRETS_REQUIRED", "0") not in ("0", "false"):
                pytest.fail(message, pytrace=False)
            pytest.skip(message)
        found = Server(client, Cluster())
        # A server that an earlier run set up still trusts that run's key.
        client.delete("/v1/sys/auth/kubernetes", headers=ROOT)
        client.delete("/v1/sys/mounts/transit", headers=ROOT)
        found.send("POST", "sys/auth/kubernetes", {"type": "jwt"})
        found.send(
            "POST",
            "auth/kubernetes/config",
            {"jwt_validation_pubkeys": [found.cluster.public_pem], "bound_issuer": ISSUER},
        )
        rules = (
            'path "secret/data/neurosphere/*" { capabilities = ["read"] }\n'
            'path "transit/encrypt/content" { capabilities = ["update"] }\n'
            'path "transit/decrypt/content" { capabilities = ["update"] }\n'
        )
        found.send("PUT", "sys/policies/acl/ns-api", {"policy": rules})
        found.send(
            "POST",
            "auth/kubernetes/role/ns-api",
            {
                "role_type": "jwt",
                "user_claim": "sub",
                "bound_audiences": ["vault"],
                "bound_subject": "system:serviceaccount:neurosphere:ns-api",
                "token_policies": ["ns-api"],
                "token_ttl": "10m",
            },
        )
        found.send("POST", "sys/mounts/transit", {"type": "transit"})
        found.send("POST", "transit/keys/content", {})
        yield found


def _session(
    server: Server, tmp_path: Path, *, sent: str | None = None, role: str = "ns-api"
) -> VaultSession:
    path = tmp_path / f"{uuid.uuid4().hex}.jwt"
    path.write_text(server.cluster.token() if sent is None else sent, encoding="ascii")
    return VaultSession(ADDRESS, role, ProjectedToken(path, audience="vault", issuer=ISSUER))


def _reader(session: VaultSession) -> VaultKvReader:
    return VaultKvReader(session, mount="secret", path_prefix="neurosphere")


def _reference(path: str, key: str = "api-key") -> CredentialReference:
    members = {"kind": "vault_kv", "vault_mount": "secret", "vault_path": path, "vault_key": key}
    return CredentialReference.model_validate(members)


async def test_a_value_is_read_and_its_rotation_followed(server: Server, tmp_path: Path) -> None:
    path, first, second = f"neurosphere/{uuid.uuid4().hex}", uuid.uuid4().hex, uuid.uuid4().hex
    reader = _reader(_session(server, tmp_path))
    server.put(path, **{"api-key": first})
    assert (await reader.read(_reference(path))).get_secret_value() == first
    server.put(path, **{"api-key": second})
    assert (await reader.read(_reference(path))).get_secret_value() == second


async def test_a_path_with_unusual_characters(server: Server, tmp_path: Path) -> None:
    path, value = f"neurosphere/a%2F{uuid.uuid4().hex}+b", uuid.uuid4().hex
    server.send("POST", "secret/data/" + path.replace("%", "%25"), {"data": {"api-key": value}})
    reader = _reader(_session(server, tmp_path))
    assert (await reader.read(_reference(path))).get_secret_value() == value


async def test_the_failures_of_a_real_server(server: Server, tmp_path: Path) -> None:
    path = f"neurosphere/{uuid.uuid4().hex}"
    server.put(path, other="x")
    server.put("elsewhere/x", **{"api-key": "x"})
    reader = _reader(_session(server, tmp_path))
    for reference in (_reference(path), _reference("neurosphere/missing")):
        with pytest.raises(SecretReaderUnavailableError) as caught:
            await reader.read(reference)
        assert caught.value.reason == "credential_unavailable"
    # The server's own policy, with this package's allowlist switched off.
    wide = VaultKvReader(_session(server, tmp_path), mount="secret", path_prefix="elsewhere")
    with pytest.raises(SecretReaderUnavailableError) as caught:
        await wide.read(_reference("elsewhere/x"))
    assert caught.value.reason == "credential_unavailable"


async def test_a_login_the_server_refuses(server: Server, tmp_path: Path) -> None:
    path = f"neurosphere/{uuid.uuid4().hex}"
    server.put(path, **{"api-key": "x"})
    forged = Cluster().token()
    another = server.cluster.token(sub="system:serviceaccount:default:other")
    for session in (
        _session(server, tmp_path, sent=forged),
        _session(server, tmp_path, sent=another),
        _session(server, tmp_path, role="missing"),
    ):
        with pytest.raises(SecretReaderUnavailableError) as caught:
            await _reader(session).read(_reference(path))
        assert caught.value.reason == "credential_unavailable"


async def test_a_revoked_client_token_is_replaced(server: Server, tmp_path: Path) -> None:
    path, value = f"neurosphere/{uuid.uuid4().hex}", uuid.uuid4().hex
    server.put(path, **{"api-key": value})
    reader = _reader(_session(server, tmp_path))
    await reader.read(_reference(path))
    server.send("PUT", "sys/leases/revoke-prefix/auth/kubernetes", {})
    assert (await reader.read(_reference(path))).get_secret_value() == value


async def test_transit_wraps_across_a_key_rotation(server: Server, tmp_path: Path) -> None:
    wrapper = VaultTransitKeyWrapper("transit/content", _session(server, tmp_path))
    old = await seal(b"prompt", b"aad", wrapper)
    server.send("POST", "transit/keys/content/rotate", {})
    new = await seal(b"prompt", b"aad", wrapper)
    assert old.key_id != new.key_id
    for envelope in (old, new):
        assert await open_envelope(envelope, b"aad", wrapper) == b"prompt"
    broken = await wrapper.wrap(b"k" * 32)
    flipped = broken.value[:-8] + b"AAAAAAA="
    with pytest.raises(EnvelopeError) as caught:
        await wrapper.unwrap(type(broken)(broken.key_id, broken.algorithm, flipped))
    assert caught.value.reason == "content_integrity_failed"


async def test_a_missing_transit_key_stops_the_write(server: Server, tmp_path: Path) -> None:
    wrapper = VaultTransitKeyWrapper("transit/absent", _session(server, tmp_path))
    with pytest.raises(EnvelopeError) as caught:
        await wrapper.wrap(b"k" * 32)
    assert caught.value.reason == "key_wrap_unavailable"
