"""One :class:`ReaderCase` per reader: recorded transports for AWS, Google and Vault, a real
directory in the kubelet's layout for Kubernetes."""

from __future__ import annotations

import base64
import json
import os
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import httpx
import pytest
from cloudauth_support import (  # pyright: ignore[reportMissingImports]
    ACCOUNT,
    CANARY,
    PROJECT,
    REGION,
    ROLE,
    SUBJECT,
    AwsRecorder,
    eks,
    metadata_transport,
    sts_answer,
    token_file,
)
from neurosphere_adapters_cloudauth.readers.aws import AwsSecretsManagerReader
from neurosphere_adapters_cloudauth.readers.gcp import GcpSecretManagerReader
from neurosphere_adapters_cloudauth.readers.kubernetes import KubernetesSecretFileReader
from neurosphere_adapters_cloudauth.readers.vault import VaultKvReader
from neurosphere_adapters_cloudauth.tokens.metadata import GkeIdentity
from neurosphere_adapters_cloudauth.vault import VaultSession
from secret_reader_checks import ReaderCase  # pyright: ignore[reportMissingImports]

__all__ = ["CASES", "write_secret"]


def _arn(account: str = ACCOUNT, region: str = REGION, name: str = "ns/producer-a1b2c3") -> str:
    return f"arn:aws:secretsmanager:{region}:{account}:secret:{name}"


def _aws(value: str) -> dict[str, str]:
    return {"kind": "aws_secrets_manager", "secret_arn": value}


def aws_case(tmp_path: Path, cls: type[Any] = AwsSecretsManagerReader) -> ReaderCase:
    refusals = {
        "denied": (400, "AccessDeniedException"),
        "missing": (400, "ResourceNotFoundException"),
        "throttled": (400, "ThrottlingException"),
        "server": (500, "InternalServiceError"),
    }

    def open_reader(case: ReaderCase) -> Any:
        def sts(request: Any) -> tuple[int, str]:
            case.calls.append("sts")
            assert request.url == f"https://sts.{REGION}.amazonaws.com/"
            assert "authorization" not in {k.lower() for k in request.headers}
            return sts_answer(ROLE)(request) if case.mode != "identity" else (403, "<Error/>")

        def secret(request: Any) -> tuple[int, str]:
            case.calls.append("secretsmanager")
            assert request.url == f"https://secretsmanager.{REGION}.amazonaws.com/"
            asked = json.loads(request.body)["SecretId"]
            if case.mode in refusals:
                status, code = refusals[case.mode]
                return status, json.dumps({"__type": code, "message": f"{asked} {case.value}"})
            if case.mode == "malformed":
                return 200, "{" + case.value
            if case.mode == "binary":
                raw = base64.b64encode(case.value.encode()).decode()
                return 200, json.dumps({"ARN": asked, "SecretBinary": raw})
            arn = _arn(name="ns/other-a1b2c3") if case.mode == "another" else asked
            return 200, json.dumps({"ARN": arn, "SecretString": case.value})

        hook: Any = secret
        if case.mode == "timeout":
            hook = TimeoutError(f"{_arn()} {case.value}")
        recorder = AwsRecorder({"sts": sts, "secretsmanager": hook})
        return cls(
            eks(tmp_path, recorder),
            accounts=frozenset({ACCOUNT}),
            region=REGION,
            client_factory=recorder,
        )

    return ReaderCase(
        open=open_reader,
        good=_aws(_arn()),
        foreign=(_aws(_arn(account="999999999999")), _aws(_arn(region="us-east-1"))),
        failures=(*refusals, "malformed", "binary", "another", "timeout", "identity"),
    )


def _gcp(project: str) -> dict[str, str]:
    name = f"projects/{project}/secrets/producer-key/versions/latest"
    return {"kind": "gcp_secret_manager", "secret_version_name": name}


def gcp_case(tmp_path: Path, cls: type[Any] = GcpSecretManagerReader) -> ReaderCase:
    statuses = {"bad": 400, "denied": 403, "missing": 404, "throttled": 429, "server": 503}

    def open_reader(case: ReaderCase) -> Any:
        email = "node@developer.gserviceaccount.com" if case.mode == "identity" else SUBJECT
        metadata, _seen = metadata_transport(email)

        def identity(request: httpx.Request) -> httpx.Response:
            case.calls.append("metadata")
            assert request.url.host == "metadata.google.internal"
            return metadata.handler(request)  # type: ignore[return-value]

        def handle(request: httpx.Request) -> httpx.Response:
            case.calls.append("secretmanager")
            assert request.url.scheme == "https"
            assert request.url.host == "secretmanager.googleapis.com"
            if case.mode == "timeout":
                raise httpx.ReadTimeout(f"{request.url} {case.value}", request=request)
            if case.mode in statuses:
                return httpx.Response(statuses[case.mode], json={"error": case.value})
            if case.mode == "redirect":
                return httpx.Response(307, headers={"location": "https://evil.test/"})
            if case.mode == "malformed":
                return httpx.Response(200, text=case.value)
            data = base64.b64encode(case.value.encode()).decode()
            if case.mode == "not_text":
                data = base64.b64encode(b"\xff\xfe\xff").decode()
            secret = "other" if case.mode == "another" else "producer-key"
            name = f"projects/123/secrets/{secret}/versions/3"
            return httpx.Response(200, json={"name": name, "payload": {"data": data}})

        return cls(
            GkeIdentity(SUBJECT, transport=httpx.MockTransport(identity)),
            projects=frozenset({PROJECT}),
            transport=httpx.MockTransport(handle),
        )

    return ReaderCase(
        open=open_reader,
        good=_gcp(PROJECT),
        foreign=(_gcp("someone-else"), _gcp(PROJECT + "x")),
        failures=(
            *statuses,
            "redirect",
            "malformed",
            "not_text",
            "another",
            "timeout",
            "identity",
        ),
    )


def write_secret(root: Path, name: str, values: Mapping[str, bytes]) -> None:
    """The kubelet's layout: ``<key>`` -> ``..data/<key>``, ``..data`` -> a dated directory."""
    directory = root / name
    dated = directory / f"..2026_12_28_{uuid.uuid4().hex}"
    dated.mkdir(parents=True)
    for key, value in values.items():
        (dated / key).write_bytes(value)
    data, staged = directory / "..data", directory / "..data_tmp"
    try:
        os.symlink(dated.name, staged, target_is_directory=True)
    except OSError:
        pytest.skip("this account may not create symbolic links")
    if os.name == "nt" and data.is_symlink():
        data.rmdir()  # Windows cannot replace a directory link in one step
    os.replace(staged, data)
    for key in values:
        link = directory / key
        if not link.is_symlink():
            os.symlink(os.path.join("..data", key), link)


def _k8s(name: str, key: str) -> dict[str, str]:
    return {
        "kind": "kubernetes_secret",
        "kubernetes_secret_name": name,
        "kubernetes_secret_key": key,
    }


def kubernetes_case(tmp_path: Path, cls: type[Any] = KubernetesSecretFileReader) -> ReaderCase:
    root = tmp_path / "mounts"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "token").write_text(CANARY, encoding="utf-8")

    class _Provider:
        """Writes the value the case holds just before the reader looks for it."""

        def __init__(self, case: ReaderCase) -> None:
            self.case = case
            self.reader = cls([root])

        def __repr__(self) -> str:
            return repr(self.reader)

        async def read(self, reference: Any) -> Any:
            name = reference.kubernetes_secret_name
            if name == "producer" and self.case.mode != "missing":
                value = self.case.value.encode()
                if self.case.mode == "not_text":
                    value = b"\xff\xfe" + CANARY.encode()
                write_secret(root, name, {"api-key": value})
                self.case.calls.append("file")
            return await self.reader.read(reference)

    def open_reader(case: ReaderCase) -> Any:
        if case.mode == "missing":
            root.rename(tmp_path / f"gone-{time.time_ns()}")
            root.mkdir()
        return _Provider(case)

    write_secret(root, "neighbour", {"key": CANARY.encode()})
    escape = root / "escape"
    escape.mkdir()
    os.symlink(outside / "token", escape / "absolute")
    os.symlink(os.path.join("..", "..", "outside", "token"), escape / "relative")
    os.symlink(os.path.join("..", "neighbour", "key"), escape / "sibling")
    (escape / "directory").mkdir()
    os.symlink(outside, root / "linked", target_is_directory=True)
    return ReaderCase(
        open=open_reader,
        good=_k8s("producer", "api-key"),
        foreign=(
            _k8s("escape", "absolute"),
            _k8s("escape", "relative"),
            _k8s("escape", "sibling"),
            _k8s("escape", "directory"),
            _k8s("linked", "token"),
        ),
        failures=("not_text", "missing"),
    )


VAULT = "https://vault.example.test:8200"


def _kv(mount: str = "ns-kv-mount", path: str = "neurosphere/producer") -> dict[str, str]:
    return {"kind": "vault_kv", "vault_mount": mount, "vault_path": path, "vault_key": "api-key"}


def vault_case(tmp_path: Path, cls: type[Any] = VaultKvReader) -> ReaderCase:
    statuses = {"bad": 400, "denied": 403, "missing": 404, "standby": 429, "sealed": 503}

    def open_reader(case: ReaderCase) -> Any:
        def handle(request: httpx.Request) -> httpx.Response:
            assert str(request.url).startswith(VAULT + "/v1/")
            if request.url.path == "/v1/auth/kubernetes/login":
                case.calls.append("login")
                sent = json.loads(request.content)
                assert sent["role"] == "ns-api" and set(sent) == {"role", "jwt"}
                if case.mode == "identity":
                    return httpx.Response(400, json={"errors": [CANARY]})
                granted = {"client_token": CANARY + "client", "lease_duration": 3600}
                return httpx.Response(200, json={"auth": granted})
            case.calls.append("read")
            assert request.headers["x-vault-token"] == CANARY + "client"
            assert request.url.path == "/v1/ns-kv-mount/data/neurosphere/producer"
            if case.mode == "timeout":
                raise httpx.ConnectTimeout(f"{request.url} {case.value}", request=request)
            if case.mode == "redirect":
                return httpx.Response(307, headers={"location": "https://evil.test/"})
            if case.mode in statuses:
                return httpx.Response(statuses[case.mode], json={"errors": [case.value]})
            if case.mode == "malformed":
                return httpx.Response(200, text=case.value)
            data = {"other": case.value} if case.mode == "no_field" else {"api-key": case.value}
            return httpx.Response(200, json={"data": {"data": data, "metadata": {"version": 1}}})

        audience = "wrong" if case.mode == "audience" else "vault"
        identity = token_file(tmp_path, audience)
        if case.mode == "audience":
            identity._audience = "vault"  # the file holds a token for someone else
        session = VaultSession(VAULT, "ns-api", identity, transport=httpx.MockTransport(handle))
        return cls(session, mount="ns-kv-mount", path_prefix="neurosphere")

    return ReaderCase(
        open=open_reader,
        good=_kv(),
        foreign=(
            _kv(mount="sys"),
            _kv(path="other/producer"),
            _kv(path="neurosphere-other/producer"),
            _kv(path="neurosphere/../producer2"),
        ),
        failures=(
            *statuses,
            "redirect",
            "malformed",
            "no_field",
            "timeout",
            "identity",
            "audience",
        ),
    )


CASES: dict[str, Callable[..., ReaderCase]] = {
    "aws_secrets_manager": aws_case,
    "gcp_secret_manager": gcp_case,
    "kubernetes_secret": kubernetes_case,
    "vault_kv": vault_case,
}
