"""PRP-93: only RS256 with a pinned RSA key verifies; the token never picks the algorithm."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from neurosphere_core.auth.jwt.jwks import parse_jwks
from neurosphere_core.errors import DependencyTransientError, UnauthorizedError

from ..jwt.jwt_helpers import hs256_with_public_key, signer, unsigned_token
from .oidc_helpers import KID, claims, make, token

SHARED = b"a-symmetric-key-published-by-mistake"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _oct_jwk(kid: str) -> dict[str, Any]:
    return {"kty": "oct", "kid": kid, "alg": "HS256", "use": "sig", "k": _b64(SHARED)}


def _hs256(kid: str) -> str:
    head = _b64(json.dumps({"alg": "HS256", "kid": kid}).encode())
    body = _b64(json.dumps(claims()).encode())
    mac = hmac.new(SHARED, f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(mac)}"


async def _reason(raw: str, *, jwks: Any = None) -> str | None:
    validator, _, _ = make(jwks=jwks)
    with pytest.raises(UnauthorizedError) as info:
        await validator.validate(raw)
    return info.value.reason


@pytest.mark.parametrize("alg", ["none", "None", "NONE"])
async def test_unsigned_token_is_refused(alg: str) -> None:
    assert await _reason(unsigned_token({"alg": alg, "kid": KID}, claims())) == (
        "disallowed_algorithm"
    )


async def test_hs256_signed_with_the_public_key_is_refused() -> None:
    assert await _reason(hs256_with_public_key(claims(), KID)) == "disallowed_algorithm"


async def test_oct_key_with_the_tokens_kid_is_refused() -> None:
    jwks = {"keys": [*signer("other").jwks()["keys"], _oct_jwk(KID)]}
    assert set(parse_jwks(jwks)) == {"other"}  # the symmetric key is dropped
    assert await _reason(_hs256(KID), jwks=jwks) == "disallowed_algorithm"
    # The same kid under an RS256 header finds no key at all.
    assert await _reason(token(), jwks=jwks) == "unknown_kid"


async def test_jwks_with_only_an_oct_key_is_unusable() -> None:
    validator, _, _ = make(jwks={"keys": [_oct_jwk(KID)]})
    with pytest.raises(DependencyTransientError) as info:
        await validator.validate(token())
    assert info.value.reason == "jwks_invalid"


@pytest.mark.parametrize("alg", ["RS384", "RS512", "PS256"])
async def test_other_rsa_algorithms_are_refused(alg: str) -> None:
    key = signer(KID)._private_key  # pyright: ignore[reportPrivateUsage]
    raw = jwt.encode(claims(), key, algorithm=alg, headers={"kid": KID})
    assert await _reason(raw) == "disallowed_algorithm"


async def test_missing_algorithm_and_missing_kid_are_refused() -> None:
    assert await _reason(unsigned_token({"kid": KID}, claims(), "c2ln")) == "disallowed_algorithm"
    assert await _reason(unsigned_token({"alg": "RS256"}, claims(), "c2ln")) == "missing_kid"


async def test_key_declared_for_encryption_or_too_short_is_not_used() -> None:
    encryption = {**signer(KID).jwks()["keys"][0], "use": "enc"}
    # Deliberately weak: the point of the test is that a 1024-bit key is dropped.
    weak = rsa.generate_private_key(public_exponent=65537, key_size=1024)  # noqa: S505
    short = {**RSAAlgorithm.to_jwk(weak.public_key(), as_dict=True), "kid": KID, "use": "sig"}
    for unusable in (encryption, short):
        jwks = {"keys": [*signer("other").jwks()["keys"], unusable]}
        assert await _reason(token(), jwks=jwks) == "unknown_kid"


async def test_forged_and_stripped_signatures_are_refused() -> None:
    assert await _reason(token(kid="attacker", headers={"kid": KID})) == "invalid_signature"
    assert await _reason(token().rsplit(".", 1)[0] + ".") == "invalid_signature"
