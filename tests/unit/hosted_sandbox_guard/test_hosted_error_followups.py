"""PRP-67 follow-ups (#455): hosted grant/seed error handling, through the real Key Vault fetch.

No network: Key Vault answers through ``httpx.MockTransport`` (the ``httpx.Client`` constructor is
the seam, as the callers do not pass a transport). Sentinels are obviously fake and must never
reach the output.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
import pytest
from neurosphere_core.errors import NeuroSphereError

SANDBOX = Path(__file__).resolve().parents[3] / "scripts" / "sandbox"
DEPLOYMENT = "demo-0001"
TENANT = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
OPERATOR_OID = "55555555-5555-4555-8555-555555555555"
VAULT = "nsdemo-kv.vault.azure.net"
SECRET_URI = f"https://{VAULT}/secrets/pseudonym"
SENTINEL = "SENTINEL-followup-marker-qq7"


def _load(name: str, file: str) -> ModuleType:
    if str(SANDBOX) not in sys.path:
        sys.path.insert(0, str(SANDBOX))
    spec = importlib.util.spec_from_file_location(name, SANDBOX / file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


seed = _load("sbx_seed_stack_followups_under_test", "sbx_seed_stack.py")
grant = seed.grants


def _registration(tmp_path: Path) -> Path:
    doc = {
        "schema": 1,
        "deployment_id": DEPLOYMENT,
        "cloud": "AzureCloud",
        "cosmos_host": "nsdemo-cosmos.documents.azure.com",
        "eventhubs_host": "nsdemo-ehns.servicebus.windows.net",
        "blob_host": "nsdemoarchive.blob.core.windows.net",
        "key_vault_host": VAULT,
        "database": "neurosphere",
        "event_hub": "telemetry",
        "archive_container": "ns-archive",
        "pseudonym_secret_uri": SECRET_URI,
        "workers_object_id": "6c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5",
        "customer_id": "synthco",
    }
    path = tmp_path / "registration.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _env() -> dict[str, str]:
    return {
        "NS_ENV": "prod",
        "NS_CLOUD": "commercial",
        "NS_LIVE_APPROVED": "1",
        "NS_SANDBOX_HOSTED_DEPLOYMENT_ID": DEPLOYMENT,
        "NS_AUTH_TENANT_ID": TENANT,
    }


class FakeCredential:
    def close(self) -> None:
        return None

    def get_token(self, *_scopes: str) -> Any:
        return SimpleNamespace(token="fake-token")


def _patch_vault(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    real_client = httpx.Client
    transport = httpx.MockTransport(handler)

    def client_factory(*_a: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return real_client(**kwargs)

    monkeypatch.setattr(httpx, "Client", client_factory)


def _assert_one_line(captured: Any, prefix: str) -> None:
    text = captured.err + captured.out
    lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(lines) == 1
    assert lines[0].startswith(prefix)
    assert "Traceback" not in text
    assert SENTINEL not in text


def _grant_args(tmp_path: Path) -> list[str]:
    return [
        "--object-id",
        OPERATOR_OID,
        "--role",
        "viewer",
        "--hosted",
        str(_registration(tmp_path)),
    ]


def _seed_args(tmp_path: Path) -> list[str]:
    return ["--hosted", str(_registration(tmp_path)), "--operator-object-id", OPERATOR_OID]


def _use_fake_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("azure.identity.DefaultAzureCredential", FakeCredential)
    monkeypatch.setattr(seed, "new_credential", lambda: FakeCredential())


# -- 1. NeuroSphereError after the Key Vault stage -----------------------------------------------


def test_grant_hosted_neurosphere_error_is_failed_type_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def boom(*_a: Any, **_k: Any) -> str:
        raise NeuroSphereError(SENTINEL)

    _use_fake_credentials(monkeypatch)
    monkeypatch.setattr(
        grant, "hosted_pseudonym_env", lambda *_a, **_k: {"NS_AUTH_PSEUDONYM_KEY": "x"}
    )
    monkeypatch.setattr(grant, "_principal_id", lambda **_k: "principal")
    monkeypatch.setattr(grant, "operator_domain_ids", lambda *_a, **_k: ("d1",))
    monkeypatch.setattr(grant, "_run_hosted", boom)
    code = grant.main(_grant_args(tmp_path), env=_env())
    assert code == grant.EXIT_FAILED == 3
    _assert_one_line(capsys.readouterr(), "FAILED: NeuroSphereError")


# -- 2. httpx.InvalidURL: an unexpected runtime failure, so FAILED (exit 3) ----------------------


def _invalid_url(*_a: Any, **_k: Any) -> Any:
    raise httpx.InvalidURL(SENTINEL)


def test_grant_hosted_invalid_url_is_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _use_fake_credentials(monkeypatch)
    _patch_vault(monkeypatch, _invalid_url)
    code = grant.main(_grant_args(tmp_path), env=_env())
    assert code == grant.EXIT_FAILED
    _assert_one_line(capsys.readouterr(), "FAILED: InvalidURL")


def test_seed_hosted_invalid_url_is_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _use_fake_credentials(monkeypatch)
    _patch_vault(monkeypatch, _invalid_url)
    code = seed.main(_seed_args(tmp_path), env=_env())
    assert code == seed.EXIT_FAILED
    _assert_one_line(capsys.readouterr(), "FAILED: InvalidURL")


# -- 3. Real Key Vault fetch (not stubbed) through a mock transport ------------------------------


def _connect_error(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(SENTINEL, request=request)


def _status(code: int) -> Any:
    return lambda _request: httpx.Response(code, json={"error": SENTINEL})


@pytest.mark.parametrize(
    ("handler", "code", "prefix"),
    [
        (_connect_error, 3, "FAILED: ConnectError"),
        (_status(500), 2, "REFUSED: "),
        (_status(403), 2, "REFUSED: "),
    ],
    ids=["connect-error", "http-500", "http-403"],
)
def test_grant_hosted_real_key_vault_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    handler: Any,
    code: int,
    prefix: str,
) -> None:
    _use_fake_credentials(monkeypatch)
    _patch_vault(monkeypatch, handler)
    assert grant.main(_grant_args(tmp_path), env=_env()) == code
    _assert_one_line(capsys.readouterr(), prefix)


@pytest.mark.parametrize(
    ("handler", "code", "prefix"),
    [
        (_connect_error, 3, "FAILED: ConnectError"),
        (_status(500), 2, "REFUSED: "),
        (_status(403), 2, "REFUSED: "),
    ],
    ids=["connect-error", "http-500", "http-403"],
)
def test_seed_hosted_real_key_vault_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    handler: Any,
    code: int,
    prefix: str,
) -> None:
    _use_fake_credentials(monkeypatch)
    _patch_vault(monkeypatch, handler)
    assert seed.main(_seed_args(tmp_path), env=_env()) == code
    _assert_one_line(capsys.readouterr(), prefix)
