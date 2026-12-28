"""AWS Secrets Manager: ``GetSecretValue`` of the current version of one secret.

https://docs.aws.amazon.com/secretsmanager/latest/apireference/API_GetSecretValue.html (read
2026-12-28). The ARN must be in an allowed account and in the configured region, which is also the
only region a request goes to. Only ``SecretString`` is read; a binary secret is refused.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from neurosphere_core.admin.connectors.references import AwsSecretRef, ParsedReference
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.quiet import quiet
from neurosphere_adapters_cloudauth.readers.base import SingleKindReader, usable_value
from neurosphere_adapters_cloudauth.regions import AWS_REGIONS

if TYPE_CHECKING:
    from botocore.credentials import Credentials

    from neurosphere_adapters_cloudauth.tokens.aws import AwsClientFactory

__all__ = ["AwsSecretsManagerReader"]


class AwsSecretsManagerReader(SingleKindReader):
    kind = "aws_secrets_manager"

    def __init__(
        self,
        credentials: Credentials,
        *,
        accounts: frozenset[str],
        region: str,
        client_factory: AwsClientFactory | None = None,
    ) -> None:
        if client_factory is None:
            from neurosphere_adapters_cloudauth.tokens.aws import aws_client

            client_factory = aws_client
        self._credentials = credentials
        self._accounts = accounts
        self._region = region
        self._client = client_factory

    def allowed(self, parsed: ParsedReference) -> bool:
        return (
            isinstance(parsed, AwsSecretRef)
            and parsed.partition == "aws"
            and parsed.region == self._region
            and parsed.region in AWS_REGIONS
            and parsed.account_id in self._accounts
        )

    def _get(self, arn: str) -> Any:
        with quiet():
            client = self._client("secretsmanager", self._region, self._credentials)
            try:
                return client.get_secret_value(SecretId=arn)
            finally:
                client.close()

    async def fetch(self, parsed: ParsedReference) -> SecretStr:
        assert isinstance(parsed, AwsSecretRef)
        arn = f"arn:aws:secretsmanager:{parsed.region}:{parsed.account_id}:secret:{parsed.name}"
        answer = await asyncio.to_thread(self._get, arn)
        if answer.get("ARN") != arn:
            raise ValueError("the answer is about another secret")
        return usable_value(answer.get("SecretString"))
