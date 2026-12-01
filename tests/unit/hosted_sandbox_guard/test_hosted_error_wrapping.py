"""PRP-67 item 5: hosted grant/seed scripts end failures as one typed line, never a traceback.

No network: Key Vault answers through ``httpx.MockTransport``; credentials and clients are fakes.
Sentinels are placed in exception messages and response bodies and must never reach the output.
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
from azure.core.exceptions import AzureError

SANDBOX = Path(__file__).resolve().parents[3] / "scripts" / "sandbox"
DEPLOYMENT = "demo-0001"
TENANT = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
OPERATOR_OID = "55555555-5555-4555-8555-555555555555"
VAULT = "nsdemo-kv.vault.azure.net"
SECRET_URI = f"https://{VAULT}/secrets/pseudonym"
SENTINEL = "SENTINEL-leak-marker-zz9"


def _load(name: str, file: str) -> ModuleType:
    if str(SANDBOX) not in sys.path:
        sys.path.insert(0, str(SANDBOX))
    spec = importlib.util.spec_from_file_location(name, SANDBOX / file)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


seed = _load("sbx_seed_stack_wrapping_under_test", "sbx_seed_stack.py")
grant = seed.grants
guard = _load("sbx_guard_wrapping_under_test", "sbx_guard.py")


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


def _env(**extra: str) -> dict[str, str]:
    env = {
        "NS_ENV": "prod",
        "NS_CLOUD": "commercial",
        "NS_LIVE_APPROVED": "1",
        "NS_SANDBOX_HOSTED_DEPLOYMENT_ID": DEPLOYMENT,
        "NS_AUTH_TENANT_ID": TENANT,
    }
    env.update(extra)
    return env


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


def _fetch() -> str:
    return grant.fetch_pseudonym_secret(
        SECRET_URI, vault_endpoint=f"https://{VAULT}/", token="fake-token"
    )


def _assert_one_line(captured: Any, prefix: str) -> None:
    text = captured.err + captured.out
    lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(lines) == 1
    assert lines[0].startswith(prefix)
    assert "Traceback" not in text
    assert SENTINEL not in text


# -- fetch_pseudonym_secret ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        f"<html>{SENTINEL}</html>".encode(),
        json.dumps([SENTINEL]).encode(),
        json.dumps({"value": 12345, "other": SENTINEL}).encode(),
        json.dumps({"other": SENTINEL}).encode(),
        json.dumps({"value": ""}).encode(),
    ],
)
def test_fetch_bad_200_body_raises_guard_error_without_the_body(
    monkeypatch: pytest.MonkeyPatch, body: bytes
) -> None:
    _patch_vault(monkeypatch, lambda _request: httpx.Response(200, content=body))
    with pytest.raises(grant.GuardError) as info:
        _fetch()
    assert SENTINEL not in str(info.value)


def test_fetch_good_value_still_works(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_vault(monkeypatch, lambda _request: httpx.Response(200, json={"value": "abc-value"}))
    assert _fetch() == "abc-value"


# -- grant hosted path --------------------------------------------------------------------------


def _grant_args(tmp_path: Path) -> list[str]:
    return [
        "--object-id",
        OPERATOR_OID,
        "--role",
        "viewer",
        "--hosted",
        str(_registration(tmp_path)),
    ]


@pytest.mark.parametrize(
    "factory",
    [
        lambda: AzureError(SENTINEL),
        lambda: httpx.ConnectError(SENTINEL),
        lambda: OSError(SENTINEL),
    ],
)
def test_grant_hosted_transport_errors_end_as_failed_type_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    factory: Any,
) -> None:
    error = factory()

    def boom(*_a: Any, **_k: Any) -> Any:
        raise error

    monkeypatch.setattr("azure.identity.DefaultAzureCredential", FakeCredential)
    monkeypatch.setattr(grant, "hosted_pseudonym_env", boom)
    code = grant.main(_grant_args(tmp_path), env=_env())
    assert code == grant.EXIT_FAILED == 3
    captured = capsys.readouterr()
    _assert_one_line(captured, "FAILED: ")
    assert type(error).__name__ in captured.err


def test_grant_hosted_cosmos_stage_error_is_wrapped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def boom(*_a: Any, **_k: Any) -> str:
        raise AzureError(SENTINEL)

    monkeypatch.setattr("azure.identity.DefaultAzureCredential", FakeCredential)
    monkeypatch.setattr(
        grant, "hosted_pseudonym_env", lambda *_a, **_k: {"NS_AUTH_PSEUDONYM_KEY": "x"}
    )
    monkeypatch.setattr(grant, "_principal_id", lambda **_k: "principal")
    monkeypatch.setattr(grant, "operator_domain_ids", lambda *_a, **_k: ("d1",))
    monkeypatch.setattr(grant, "_run_hosted", boom)
    code = grant.main(_grant_args(tmp_path), env=_env())
    assert code == grant.EXIT_FAILED
    _assert_one_line(capsys.readouterr(), "FAILED: AzureError")


@pytest.mark.parametrize(
    "body",
    [f"<html>{SENTINEL}</html>".encode(), json.dumps([SENTINEL]).encode()],
)
def test_grant_hosted_bad_vault_body_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    body: bytes,
) -> None:
    monkeypatch.setattr("azure.identity.DefaultAzureCredential", FakeCredential)
    _patch_vault(monkeypatch, lambda _request: httpx.Response(200, content=body))
    code = grant.main(_grant_args(tmp_path), env=_env())
    assert code == grant.EXIT_REFUSED == 2
    captured = capsys.readouterr()
    _assert_one_line(captured, "REFUSED: ")
    assert "invalid role" not in captured.err


def test_grant_hosted_refuses_when_the_client_secret_is_set(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = grant.main(_grant_args(tmp_path), env=_env(AZURE_CLIENT_SECRET=SENTINEL))
    assert code == grant.EXIT_REFUSED
    captured = capsys.readouterr()
    _assert_one_line(captured, "REFUSED: ")
    assert "AZURE_CLIENT_SECRET is set; hosted access is Entra only" in captured.err


# -- seed hosted path ---------------------------------------------------------------------------


def _seed_args(tmp_path: Path) -> list[str]:
    return ["--hosted", str(_registration(tmp_path)), "--operator-object-id", OPERATOR_OID]


@pytest.mark.parametrize(
    "body",
    [f"<html>{SENTINEL}</html>".encode(), json.dumps([SENTINEL]).encode()],
)
def test_seed_hosted_bad_vault_body_is_refused(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    body: bytes,
) -> None:
    monkeypatch.setattr(seed, "new_credential", lambda: FakeCredential())
    _patch_vault(monkeypatch, lambda _request: httpx.Response(200, content=body))
    code = seed.main(_seed_args(tmp_path), env=_env())
    assert code == seed.EXIT_REFUSED
    _assert_one_line(capsys.readouterr(), "REFUSED: ")


def test_seed_hosted_failure_prints_the_type_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def boom(*_a: Any, **_k: Any) -> Any:
        raise OSError(SENTINEL)

    monkeypatch.setattr(seed, "new_credential", lambda: FakeCredential())
    monkeypatch.setattr(grant, "hosted_pseudonym_env", lambda *_a, **_k: {})
    monkeypatch.setattr(seed, "_seed_hosted", boom)
    code = seed.main(_seed_args(tmp_path), env=_env())
    assert code == seed.EXIT_FAILED
    captured = capsys.readouterr()
    _assert_one_line(captured, "FAILED: OSError")


def test_seed_hosted_refuses_when_the_client_secret_is_set(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = seed.main(_seed_args(tmp_path), env=_env(AZURE_CLIENT_SECRET=SENTINEL))
    assert code == seed.EXIT_REFUSED
    _assert_one_line(capsys.readouterr(), "REFUSED: ")


def test_client_secret_is_a_guarded_credential_name() -> None:
    assert "AZURE_CLIENT_SECRET" in guard.CREDENTIAL_ENV_NAMES
