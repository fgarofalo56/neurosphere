"""Broken readers: the contract must notice each of them, or it proves nothing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from cloudauth_support import capture_everything  # pyright: ignore[reportMissingImports]
from neurosphere_adapters_cloudauth.readers.aws import AwsSecretsManagerReader
from neurosphere_adapters_cloudauth.readers.gcp import GcpSecretManagerReader
from neurosphere_adapters_cloudauth.readers.kubernetes import KubernetesSecretFileReader
from neurosphere_adapters_cloudauth.readers.vault import VaultKvReader
from secret_reader_cases import CASES  # pyright: ignore[reportMissingImports]
from secret_reader_checks import (  # pyright: ignore[reportMissingImports]
    every_failure_has_one_reason,
    refuses_what_the_deployment_does_not_own,
    returns_the_value_wrapped,
)

READERS: dict[str, type[Any]] = {
    "aws_secrets_manager": AwsSecretsManagerReader,
    "gcp_secret_manager": GcpSecretManagerReader,
    "kubernetes_secret": KubernetesSecretFileReader,
    "vault_kv": VaultKvReader,
}


def _no_allowlist(base: type[Any]) -> type[Any]:
    def anywhere(self: Any, name: str, key: str) -> Path:
        return self._roots[0] / name / key

    return type("NoAllowlist", (base,), {"allowed": lambda *_: True, "_locate": anywhere})


def _talkative(base: type[Any]) -> type[Any]:
    async def read(self: Any, reference: Any) -> Any:
        try:
            return await self.fetch(self._parse(reference))
        except Exception as exc:
            raise RuntimeError(f"cannot read {reference!r}") from exc

    return type("Talkative", (base,), {"read": read})


def _unwrapped(base: type[Any]) -> type[Any]:
    class Text(str):
        def get_secret_value(self) -> str:
            return str(self)

    async def read(self: Any, reference: Any) -> Any:
        return Text((await base.read(self, reference)).get_secret_value())

    return type("Unwrapped", (base,), {"read": read})


@pytest.mark.parametrize(
    ("breakage", "check"),
    [
        (_no_allowlist, refuses_what_the_deployment_does_not_own),
        (_talkative, every_failure_has_one_reason),
        (_unwrapped, returns_the_value_wrapped),
    ],
    ids=["no_allowlist", "talkative", "unwrapped"],
)
@pytest.mark.parametrize("kind", sorted(READERS))
async def test_a_broken_reader_fails_the_contract(
    kind: str, breakage: Any, check: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    capture_everything(caplog)
    case = CASES[kind](tmp_path, breakage(READERS[kind]))
    with pytest.raises((AssertionError, pytest.fail.Exception)):
        await check(case, caplog)
