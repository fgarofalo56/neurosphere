"""The deployment's AWS identity: IAM roles for service accounts, and what is signed with it.

The role comes from ``NS_WORKLOAD_IDENTITY_SUBJECT`` and the token from the EKS webhook's file; STS
exchanges it (``AssumeRoleWithWebIdentity``, no AWS credentials needed,
https://docs.aws.amazon.com/STS/latest/APIReference/API_AssumeRoleWithWebIdentity.html, read
2026-12-28). Nothing is read from ``AWS_*`` variables, profiles, config files or instance
metadata, so there is no default chain to fall back to. EKS Pod Identity is not built.

Every host is ``<service>.<region>.amazonaws.com`` for a region of the explicit list. boto3 is
synchronous: callers run it in a worker thread.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from boto3.session import Session as Boto3Session
from botocore import UNSIGNED
from botocore.auth import SigV4QueryAuth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.credentials import Credentials, DeferredRefreshableCredentials
from botocore.session import Session as BotocoreSession

from neurosphere_adapters_cloudauth.errors import WorkloadIdentityError
from neurosphere_adapters_cloudauth.quiet import quiet
from neurosphere_adapters_cloudauth.regions import AWS_REGIONS
from neurosphere_adapters_cloudauth.tokens.projected import ProjectedToken

__all__ = [
    "AwsClientFactory",
    "EksCredentials",
    "aws_client",
    "aws_endpoint",
    "eks_credentials",
    "presigned_query",
    "referenced_credentials",
]

CONNECT_TIMEOUT_SECONDS: Final = 5
READ_TIMEOUT_SECONDS: Final = 10
_SERVICES: Final = frozenset({"sts", "secretsmanager", "kms"})
_SESSION_NAME: Final = "neurosphere"
_KEY_ID: Final = re.compile(r"[A-Za-z0-9_]{16,128}")
#: botocore refreshes when 15 minutes are left and refuses to go on when 10 are.
KEY_LIFETIME_SECONDS: Final = 20 * 60
KEY_AGE_SECONDS: Final = 5 * 60
_LONGEST_SESSION: Final = timedelta(hours=12)

#: ``(service, region, credentials) -> client``; tests hook a recorded transport in here.
AwsClientFactory = Callable[[str, str, Credentials | None], Any]


def aws_endpoint(service: str, region: str) -> str:
    if service not in _SERVICES or region not in AWS_REGIONS:
        raise ValueError("not a service and region of this package")
    return f"https://{service}.{region}.amazonaws.com"


class _OnlyThese:
    """A credential chain that holds exactly what the caller injected, or nothing."""

    def __init__(self, credentials: Credentials | None) -> None:
        self._credentials = credentials

    def load_credentials(self) -> Credentials | None:
        return self._credentials


def aws_client(service: str, region: str, credentials: Credentials | None) -> Any:
    """A client bound to the provider's fixed host. ``None`` credentials means unsigned calls."""
    session = BotocoreSession(
        session_vars={
            "profile": (None, None, None, None),
            "config_file": (None, None, os.devnull, None),
            "credentials_file": (None, None, os.devnull, None),
        }
    )
    session.register_component("credential_provider", _OnlyThese(credentials))
    config = Config(
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        read_timeout=READ_TIMEOUT_SECONDS,
        retries={"mode": "standard", "total_max_attempts": 1},
        signature_version=UNSIGNED if credentials is None else "v4",
        ignore_configured_endpoint_urls=True,
    )
    return Boto3Session(botocore_session=session).client(
        service,  # pyright: ignore[reportArgumentType, reportCallIssue]
        region_name=region,
        endpoint_url=aws_endpoint(service, region),
        config=config,
    )


def _same_role(assumed: object, role_arn: str) -> bool:
    """``arn:aws:sts::<account>:assumed-role/<role name>/<session>`` belongs to ``role_arn``."""
    account = role_arn.split(":")[4]
    name = role_arn.rsplit("/", 1)[1]
    return assumed == f"arn:aws:sts::{account}:assumed-role/{name}/{_SESSION_NAME}"


def _metadata(answer: Mapping[str, Any], role_arn: str) -> dict[str, str]:
    issued = answer["Credentials"]
    key_id, secret, token = (
        issued["AccessKeyId"],
        issued["SecretAccessKey"],
        issued["SessionToken"],
    )
    expiry = issued["Expiration"]
    if not _same_role((answer.get("AssumedRoleUser") or {}).get("Arn"), role_arn):
        raise ValueError("credentials of another role")
    if not all(isinstance(v, str) and v for v in (key_id, secret, token)):
        raise ValueError("incomplete credentials")
    if _KEY_ID.fullmatch(key_id) is None or not isinstance(expiry, datetime):
        raise ValueError("malformed credentials")
    now = datetime.now(UTC)
    if not now < expiry <= now + _LONGEST_SESSION + timedelta(minutes=5):
        raise ValueError("implausible expiry")
    return {
        "access_key": key_id,
        "secret_key": secret,
        "token": token,
        "expiry_time": expiry.isoformat(),
    }


class EksCredentials(DeferredRefreshableCredentials):
    """botocore ``Credentials`` that fetch on first use and refresh well before expiry.

    One object per role: two identities never share one. ``close`` drops nothing, because the
    clients that hold this object may still be closing.
    """

    def __repr__(self) -> str:
        return "EksCredentials(...)"

    async def close(self) -> None:
        return None


def eks_credentials(
    role_arn: str,
    region: str,
    token: ProjectedToken,
    *,
    client_factory: AwsClientFactory = aws_client,
) -> EksCredentials:
    """Credentials of ``role_arn``. Nothing is read or called until the first use."""

    def fetch() -> dict[str, str]:
        identity = token.read()
        try:
            with quiet():
                client = client_factory("sts", region, None)
                try:
                    answer = client.assume_role_with_web_identity(
                        RoleArn=role_arn,
                        RoleSessionName=_SESSION_NAME,
                        WebIdentityToken=identity.token.get_secret_value(),
                    )
                finally:
                    client.close()
            return _metadata(answer, role_arn)
        except Exception:  # noqa: S110
            # Outside this block, so that the SDK's exception is not on the chain.
            pass
        raise WorkloadIdentityError

    return EksCredentials(refresh_using=fetch, method="ns-web-identity")


def referenced_credentials(read: Callable[[], tuple[str, str]]) -> EksCredentials:
    """The key pair ``read`` returns, for an S3-compatible store without a cloud identity.

    It is read again once it is :data:`KEY_AGE_SECONDS` old, so a rotated pair is picked up. After
    :data:`KEY_LIFETIME_SECONDS` a failed read is an error, not the old pair.
    """

    def fetch() -> dict[str, str]:
        try:
            key_id, secret = read()
        except Exception:  # noqa: S110 - raised below, without the inner error on the chain
            pass
        else:
            expiry = datetime.now(UTC) + timedelta(seconds=KEY_LIFETIME_SECONDS)
            return {
                "access_key": key_id,
                "secret_key": secret,
                "token": "",
                "expiry_time": expiry.isoformat(),
            }
        raise WorkloadIdentityError

    return EksCredentials(refresh_using=fetch, method="ns-referenced")


def presigned_query(
    url: str, *, service: str, region: str, credentials: Credentials, expires: int
) -> str:
    """``url`` signed with SigV4 query parameters. Offline, apart from a credential refresh."""
    request = AWSRequest(method="GET", url=url)
    with quiet():
        frozen = credentials.get_frozen_credentials()
        SigV4QueryAuth(frozen, service, region, expires=expires).add_auth(request)
    return str(request.url)
