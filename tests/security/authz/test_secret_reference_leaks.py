"""PRP-94: a secret, and the name of a secret, do not leave a composed non-Azure deployment.

The readers and token providers have their own leak checks per failure
(``tests/conformance/secret_readers``, ``packages/adapters-cloudauth/tests``). This suite looks at
the outside of the service: readiness, logs, problem bodies and the published API document.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from neurosphere_adapters_cloudauth import settings as cloudauth_settings
from neurosphere_api.app import create_app
from neurosphere_api.runtime import compose_app
from neurosphere_core.cloud import Settings

CANARY = "zcanaryz" + uuid.uuid4().hex
NAMES = ("ns-hidden-name", "hidden-account", "210987654321")
ENVIRON: dict[str, dict[str, str]] = {
    "aws": {
        "NS_WORKLOAD_IDENTITY": "eks",
        "NS_WORKLOAD_IDENTITY_SUBJECT": "arn:aws:iam::210987654321:role/ns-hidden-name",
        "NS_WORKLOAD_IDENTITY_ISSUER": "https://ns-hidden-name.test",
        "NS_SECRETS_AWS_REGION": "eu-west-1",
        "NS_SECRETS_AWS_ACCOUNTS": "210987654321",
        "NS_AUTH_PSEUDONYM_KEY_REFERENCE": (
            "arn:aws:secretsmanager:eu-west-1:210987654321:secret:ns-hidden-name-a1b2c3"
        ),
    },
    "gcp": {
        "NS_WORKLOAD_IDENTITY": "gke",
        "NS_WORKLOAD_IDENTITY_SUBJECT": "ns-hidden-name@hidden-account.iam.gserviceaccount.com",
        "NS_SECRETS_GCP_PROJECTS": "hidden-account",
        "NS_AUTH_PSEUDONYM_KEY_REFERENCE": (
            "projects/hidden-account/secrets/ns-hidden-name/versions/latest"
        ),
    },
    "kubernetes": {"NS_AUTH_PSEUDONYM_KEY_REFERENCE": "kubernetes:ns-hidden-name/key"},
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """No request leaves; the error of the transport carries what a real one could."""

    def refuse(_self: Any, request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"{request.url} {CANARY}", request=request)

    async def refuse_async(self: Any, request: httpx.Request) -> httpx.Response:
        return refuse(self, request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse_async)


def _compose(
    platform: str, monkeypatch: pytest.MonkeyPatch, extra: dict[str, str]
) -> tuple[Any, str]:
    monkeypatch.setenv("NS_ENV", "prod")
    monkeypatch.setenv("NS_CLOUD", "commercial")
    monkeypatch.setenv("NS_PLATFORM", platform)
    monkeypatch.setenv("NS_AUTH_TENANT_ID", str(uuid.uuid4()))
    monkeypatch.setenv("NS_AUTH_AUDIENCES", "api://neurosphere")
    monkeypatch.setenv("NS_AUTH_CUSTOMER_ID", "contoso")
    for name, value in {**ENVIRON[platform], **extra}.items():
        monkeypatch.setenv(name, value)
    settings = Settings()
    app = create_app(settings)
    registry = compose_app(app, settings, env_probes=())
    with TestClient(app, raise_server_exceptions=False) as client:
        ready = client.get("/readyz")
        problem = client.get("/api/v1/admin/sources/connectors")
    assert ready.status_code == 503 and problem.status_code >= 400
    reasons = json.dumps([(s.name, s.state, s.reason) for s in registry.snapshot()])
    return registry, "\n".join((ready.text, problem.text, reasons))


def _clean(text: str) -> None:
    for marker in (CANARY, *NAMES):
        assert marker not in text


@pytest.mark.parametrize("platform", sorted(ENVIRON))
def test_an_unreachable_store_shows_reason_codes_only(
    platform: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    _registry, seen = _compose(platform, monkeypatch, {})
    _clean(seen + caplog.text)


@pytest.mark.parametrize("platform", sorted(ENVIRON))
@pytest.mark.parametrize("name", ["NS_AUTH_PSEUDONYM_KEY", "NS_KAFKA_SASL_PASSWORD"])
def test_a_static_secret_is_refused_without_being_repeated(
    platform: str, name: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    _registry, seen = _compose(platform, monkeypatch, {name: CANARY})
    _clean(seen + caplog.text)


def test_a_key_that_was_read_is_nowhere_to_be_seen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    (tmp_path / "ns-hidden-name").mkdir()
    (tmp_path / "ns-hidden-name" / "key").write_text(CANARY, encoding="utf-8")
    monkeypatch.setattr(cloudauth_settings, "_mount_roots", lambda _values: (str(tmp_path),))
    _registry, seen = _compose("kubernetes", monkeypatch, {})
    assert "pseudonym_key" not in seen
    _clean(seen + caplog.text)


def _examples(node: Any) -> Iterator[Any]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("example", "examples", "default"):
                yield value
            yield from _examples(value)
    elif isinstance(node, list):
        for value in node:
            yield from _examples(value)


def test_the_published_api_document_shows_no_reference() -> None:
    path = Path(__file__).resolve().parents[3] / "services" / "api" / "openapi.json"
    text = json.dumps(list(_examples(json.loads(path.read_text(encoding="utf-8")))))
    shapes = (r"arn:aws:", r"/secrets/", r"projects/[a-z]", r"/var/run/", r"vault:[a-z]+#")
    assert [shape for shape in shapes if re.search(shape, text)] == []
