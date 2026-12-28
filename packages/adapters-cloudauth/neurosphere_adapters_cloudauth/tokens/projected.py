"""The pod's projected service-account token, read from its fixed file per use.

The kubelet replaces the file before the token expires
(https://kubernetes.io/docs/concepts/storage/projected-volumes/, read 2026-12-28), so it is read
again each time and never copied or cached. Before the token leaves the pod its audience, issuer
and expiry are checked: a token for another audience (for example the Kubernetes API server's, the
default) is refused, because whoever receives it could use it there. The signature is the
recipient's to check.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

from neurosphere_core.platform.ports.tokens import AccessToken
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.errors import WorkloadIdentityError

__all__ = ["ProjectedToken"]

_MAX_BYTES: Final = 16 * 1024
#: A token this close to its end is not sent.
_MARGIN_SECONDS: Final = 10


def _claims(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3 or not all(parts):
        raise ValueError("not a compact JWT")
    body = parts[1] + "=" * (-len(parts[1]) % 4)
    claims = json.loads(base64.b64decode(body, altchars=b"-_", validate=True))
    if not isinstance(claims, dict):
        raise ValueError("claims are not an object")
    return claims


class ProjectedToken:
    """One audience's token file. ``read`` is blocking file I/O: call it in a worker thread."""

    def __init__(
        self,
        path: str | Path,
        *,
        audience: str,
        issuer: str,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._path = Path(path)
        self._audience = audience
        self._issuer = issuer
        self._clock = clock

    def _checked(self) -> AccessToken:
        with self._path.open("rb") as file:
            raw = file.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError("too large for a token")
        token = raw.decode("ascii").strip()
        claims = _claims(token)
        audience, expiry = claims.get("aud"), claims.get("exp")
        # Exactly one audience: a token that is also valid elsewhere is not sent.
        if audience not in (self._audience, [self._audience]) or claims.get("iss") != self._issuer:
            raise ValueError("another audience or issuer")
        if isinstance(expiry, bool) or not isinstance(expiry, int):
            raise ValueError("no usable expiry")
        if expiry <= self._clock() + _MARGIN_SECONDS:
            raise ValueError("expired")
        return AccessToken(token=SecretStr(token), expires_on=expiry)

    def read(self) -> AccessToken:
        try:
            return self._checked()
        except (OSError, ValueError, RecursionError):  # includes JSON, base64 and ASCII errors
            pass
        raise WorkloadIdentityError
