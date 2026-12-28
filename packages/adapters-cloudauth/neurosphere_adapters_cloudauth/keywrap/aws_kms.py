"""AWS KMS ``Encrypt`` and ``Decrypt`` with one symmetric key, named by its full key ARN.

https://docs.aws.amazon.com/kms/latest/APIReference/API_Encrypt.html and ``API_Decrypt.html`` (read
2026-12-28). ``KeyId`` is sent on decrypt as well, so KMS uses only that key. An alias is refused:
it can be pointed at another key.
"""

from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING, Any, Final

from botocore.exceptions import ClientError
from neurosphere_core.crypto.errors import CONTENT_INTEGRITY_FAILED, EnvelopeError

from neurosphere_adapters_cloudauth.keywrap.base import BINDING, PlatformKeyWrapper, refuse_key
from neurosphere_adapters_cloudauth.quiet import quiet
from neurosphere_adapters_cloudauth.regions import AWS_REGIONS
from neurosphere_adapters_cloudauth.tokens.aws import AwsClientFactory, aws_client

if TYPE_CHECKING:
    from botocore.credentials import Credentials

__all__ = ["AwsKmsKeyWrapper"]

_KEY_ARN: Final = re.compile(
    r"arn:aws:kms:(?P<region>[a-z0-9-]{1,32}):(?P<account>[0-9]{12}):key/"
    r"([0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}|mrk-[0-9a-f]{32})"
)
_CONTEXT: Final = {"purpose": BINDING}
_TAMPERED: Final = frozenset({"InvalidCiphertextException", "IncorrectKeyException"})


class AwsKmsKeyWrapper(PlatformKeyWrapper):
    algorithm = "AWS-KMS-SYMMETRIC-DEFAULT"

    def __init__(
        self,
        key_arn: str,
        credentials: Credentials,
        *,
        accounts: frozenset[str],
        region: str,
        client_factory: AwsClientFactory = aws_client,
    ) -> None:
        match = _KEY_ARN.fullmatch(key_arn)
        if (
            match is None
            or match["region"] != region
            or region not in AWS_REGIONS
            or match["account"] not in accounts
        ):
            refuse_key()
        self._arn = key_arn
        self._region = region
        self._credentials = credentials
        self._client = client_factory

    @property
    def key_id(self) -> str:
        return self._arn

    def is_own(self, recorded: str) -> bool:
        return recorded == self._arn

    def _call(self, operation: str, **values: Any) -> Any:
        with quiet():
            client = self._client("kms", self._region, self._credentials)
            try:
                return getattr(client, operation)(
                    KeyId=self._arn, EncryptionContext=_CONTEXT, **values
                )
            finally:
                client.close()

    async def encrypt(self, data_key: bytes) -> tuple[str, bytes]:
        answer = await asyncio.to_thread(self._call, "encrypt", Plaintext=data_key)
        return str(answer["KeyId"]), bytes(answer["CiphertextBlob"])

    async def decrypt(self, value: bytes) -> bytes:
        refused = False
        try:
            answer = await asyncio.to_thread(self._call, "decrypt", CiphertextBlob=value)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") not in _TAMPERED:
                raise
            answer, refused = {}, True
        if refused or answer.get("KeyId") != self._arn:
            raise EnvelopeError(CONTENT_INTEGRITY_FAILED)
        return bytes(answer["Plaintext"])
