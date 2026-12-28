"""The GKE identity as the ``google.auth`` credentials the Google client libraries take."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from google.auth import credentials as google_base
from google.auth.exceptions import TransportError

from neurosphere_adapters_cloudauth.errors import IDENTITY_UNAVAILABLE, WorkloadIdentityError
from neurosphere_adapters_cloudauth.tokens.metadata import GkeIdentity

__all__ = ["GkeCredentials"]


class GkeCredentials(google_base.Credentials):
    """Refreshed by the library shortly before expiry; its ``request`` argument is not used."""

    def __init__(self, identity: GkeIdentity, *scopes: str) -> None:
        super().__init__()  # pyright: ignore[reportUnknownMemberType]
        self._identity = identity
        self._fixed_scopes = scopes

    def __repr__(self) -> str:
        return "GkeCredentials(...)"

    @property
    def service_account_email(self) -> str:
        return self._identity.subject

    def refresh(self, request: Any) -> None:
        try:
            access = self._identity.fetch(*self._fixed_scopes)
        except WorkloadIdentityError:
            access = None
        if access is None:
            # The library's own type, which the object store already reads as transient.
            raise TransportError(IDENTITY_UNAVAILABLE)
        self.token = access.token.get_secret_value()
        # The library compares with a naive UTC time.
        self.expiry = datetime.fromtimestamp(access.expires_on, UTC).replace(tzinfo=None)

    async def close(self) -> None:
        return None
