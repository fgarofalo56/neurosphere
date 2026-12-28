"""Fakes and recorded shapes for the cloudauth tests. No socket is ever opened.

Every value that stands for a secret is made at run time and contains :data:`CANARY`, so one search
of the captured output proves that none of them left.
"""

from __future__ import annotations

import base64
import json
import logging
import time
import traceback
import uuid
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from botocore.awsrequest import AWSResponse
from neurosphere_adapters_cloudauth.tokens.aws import EksCredentials, aws_client, eks_credentials
from neurosphere_adapters_cloudauth.tokens.metadata import GkeIdentity
from neurosphere_adapters_cloudauth.tokens.projected import ProjectedToken
from neurosphere_core.cloud import Settings
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.registry import BackendContext

CANARY = "zcanaryz" + uuid.uuid4().hex
ACCOUNT, REGION = "123456789012", "eu-west-1"
PROJECT = "acme-prod-1"
ROLE = f"arn:aws:iam::{ACCOUNT}:role/apps/ns-api"
SUBJECT = f"ns-api@{PROJECT}.iam.gserviceaccount.com"
ISSUER = "https://oidc.eks.eu-west-1.amazonaws.com/id/EXAMPLE0"

Hook = Callable[[Any], tuple[int, str]]


def jwt(**claims: Any) -> str:
    """An unsigned compact JWT that carries the canary."""
    body = {"iss": ISSUER, "exp": int(time.time()) + 3600, "sub": CANARY, **claims}

    def part(value: Mapping[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    return ".".join((part({"alg": "RS256"}), part(body), CANARY))


def token_file(tmp_path: Path, audience: str, **claims: Any) -> ProjectedToken:
    path = tmp_path / f"{uuid.uuid4().hex}.jwt"
    path.write_text(jwt(**{"aud": [audience], **claims}), encoding="ascii")
    return ProjectedToken(path, audience=audience, issuer=ISSUER)


class AwsRecorder:
    """Answers botocore at ``before-send``: requests are really serialised and signed."""

    def __init__(self, answers: dict[str, Hook | Exception]) -> None:
        self.answers = answers
        self.requests: list[Any] = []

    def __call__(self, service: str, region: str, credentials: Any) -> Any:
        client = aws_client(service, region, credentials)
        client.meta.events.register(f"before-send.{service}", self._send)
        return client

    def _send(self, request: Any, **_: Any) -> AWSResponse:
        self.requests.append(request)
        logging.getLogger("botocore.endpoint").debug("sending %s %s", request.url, CANARY)
        service = request.url.split("//")[1].split(".")[0]
        answer = self.answers[service]
        if isinstance(answer, Exception):
            raise answer
        status, body = answer(request)
        raw = body.encode()

        class _Raw:
            def stream(self, *_a: Any, **_k: Any) -> Iterator[bytes]:
                yield raw

        kind = "text/xml" if service == "sts" else "application/x-amz-json-1.1"
        return AWSResponse(request.url, status, {"content-type": kind}, _Raw())


def sts_answer(role: str = ROLE, *, seconds: int = 3600, key_id: str = "ASIA") -> Hook:
    expiry = (datetime.now(UTC) + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
    account, name = role.split(":")[4], role.rsplit("/", 1)[1]

    def answer(_request: Any) -> tuple[int, str]:
        return 200, (
            '<AssumeRoleWithWebIdentityResponse xmlns="https://sts.amazonaws.com/doc/2011-06-15/">'
            "<AssumeRoleWithWebIdentityResult><AssumedRoleUser>"
            f"<Arn>arn:aws:sts::{account}:assumed-role/{name}/neurosphere</Arn>"
            "<AssumedRoleId>AROA:neurosphere</AssumedRoleId></AssumedRoleUser><Credentials>"
            f"<SessionToken>{CANARY}session</SessionToken>"
            f"<SecretAccessKey>{CANARY}secret</SecretAccessKey>"
            f"<Expiration>{expiry}</Expiration>"
            f"<AccessKeyId>{key_id}{'0' * 16}</AccessKeyId></Credentials>"
            "</AssumeRoleWithWebIdentityResult></AssumeRoleWithWebIdentityResponse>"
        )

    return answer


def eks(tmp_path: Path, recorder: AwsRecorder, role: str = ROLE) -> EksCredentials:
    return eks_credentials(
        role, REGION, token_file(tmp_path, "sts.amazonaws.com"), client_factory=recorder
    )


def metadata_transport(
    email: str = SUBJECT, *, token: str | None = None, lifetime: Any = 3599, status: int = 200
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        headers = {"Metadata-Flavor": "Google"}
        if request.url.path.endswith("/email"):
            return httpx.Response(200, text=email, headers=headers)
        body = {
            "access_token": f"{CANARY}{len(seen)}" if token is None else token,
            "expires_in": lifetime,
            "token_type": "Bearer",
        }
        return httpx.Response(status, json=body, headers=headers)

    return httpx.MockTransport(handle), seen


def gke(**options: Any) -> GkeIdentity:
    transport, _seen = metadata_transport(**options)
    return GkeIdentity(SUBJECT, transport=transport)


def error_text(error: BaseException) -> str:
    """Everything a reporter could take from an exception: text, repr, fields and the chain."""
    parts: list[str] = []
    current: BaseException | None = error
    while current is not None:
        parts += [str(current), repr(current), repr(vars(current))]
        parts += traceback.format_exception(current)
        current = current.__cause__ or current.__context__
    return "\n".join(parts)


def no_chain(error: BaseException) -> bool:
    return error.__cause__ is None and error.__context__ is None


def capture_everything(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    for name in ("httpx", "httpcore", "botocore", "urllib3", "boto3"):
        caplog.set_level(logging.DEBUG, logger=name)


def context(
    platform: DeploymentTarget, environ: Mapping[str, str], *, env: str = "prod"
) -> BackendContext:
    settings = Settings.model_validate({"env": env, "cloud": "commercial", "platform": platform})
    return BackendContext(
        settings=settings, platform_profile=settings.platform_profile, environ=dict(environ)
    )
