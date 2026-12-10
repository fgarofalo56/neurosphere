"""PRP-87 item 7: ``bearer_headers`` accepts a ``TokenProvider`` and an Azure-shaped credential."""

from __future__ import annotations

import ast
from pathlib import Path

import neurosphere_core
import pytest
from azure.core.credentials import AccessToken as AzureAccessToken
from neurosphere_core.copilot.models.rest import bearer_headers
from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.platform.azure.tokens import AzureTokenProvider
from neurosphere_core.platform.ports import AccessToken
from pydantic import SecretStr

_RAW = "abc.def"
_EXPECTED = {
    "Authorization": "Bearer abc.def",
    "Content-Type": "application/json",
    "Accept": "text/event-stream",
    "x-ms-client-request-id": "corr-1",
}


class _AzureShaped:
    def __init__(self) -> None:
        self.scopes: tuple[str, ...] = ()

    async def get_token(self, *scopes: str) -> AzureAccessToken:
        self.scopes = scopes
        return AzureAccessToken(_RAW, 4_000_000_000)


class _PortShaped:
    async def get_token(self, *scopes: str) -> AccessToken:
        return AccessToken(token=SecretStr(_RAW), expires_on=4_000_000_000)


class _Failing:
    async def get_token(self, *scopes: str) -> AccessToken:
        raise RuntimeError("boom-secret-detail")


async def test_azure_shaped_credential_yields_identical_headers() -> None:
    cred = _AzureShaped()
    assert await bearer_headers(cred, "scope/.default", "corr-1") == _EXPECTED
    assert cred.scopes == ("scope/.default",)


async def test_token_provider_shape_yields_identical_headers() -> None:
    assert await bearer_headers(_PortShaped(), "s", "corr-1") == _EXPECTED


async def test_azure_token_provider_over_azure_credential() -> None:
    provider = AzureTokenProvider(_AzureShaped())  # type: ignore[arg-type]
    assert await bearer_headers(provider, "s", "corr-1") == _EXPECTED


async def test_token_failure_is_reason_coded_and_does_not_echo_detail() -> None:
    with pytest.raises(DependencyTransientError) as info:
        await bearer_headers(_Failing(), "s", "corr-1")
    assert info.value.reason == "token_unavailable"
    assert "boom-secret-detail" not in str(info.value)


def test_adapter_modules_import_no_azure() -> None:
    root = Path(neurosphere_core.__file__).parent
    for rel in (
        "copilot/models/approved_endpoint.py",
        "copilot/models/gating.py",
        "copilot/models/rest.py",
        "evaluation/endpoint_judge.py",
    ):
        tree = ast.parse((root / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            assert not any(n == "azure" or n.startswith("azure.") for n in names), rel
