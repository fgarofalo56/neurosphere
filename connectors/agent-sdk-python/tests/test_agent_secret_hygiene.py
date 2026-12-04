"""PRP-79 item 1: the credential never reaches repr, logs or exception text."""

from __future__ import annotations

import logging
import pickle
import uuid
from typing import Any

import httpx
import neurosphere_agent as ns
import pytest
from neurosphere_agent._client import EdgeClient
from neurosphere_agent._secret import Secret

BASE = "https://edge.example.test"
TOKEN = "ns-" + uuid.uuid4().hex


@pytest.fixture(autouse=True)
def _reset() -> Any:
    ns.shutdown()
    yield
    ns.shutdown()


def test_secret_holder_hides_value() -> None:
    secret = Secret(TOKEN)
    assert TOKEN not in repr(secret)
    assert TOKEN not in str(secret)
    assert TOKEN not in f"{secret!r} {secret}"
    assert secret.reveal() == TOKEN
    with pytest.raises(TypeError):
        pickle.dumps(secret)
    with pytest.raises(AttributeError):
        secret._value = "x"  # type: ignore[misc]


def test_client_repr_and_vars_hide_token() -> None:
    client = EdgeClient(BASE, Secret(TOKEN), transport=httpx.MockTransport(lambda r: None))  # type: ignore[arg-type,return-value]
    try:
        assert TOKEN not in repr(client)
        assert TOKEN not in repr(vars(client))
    finally:
        client.close()


@pytest.mark.parametrize("status", [401, 429, 503, 415, 500])
def test_logs_never_contain_token_or_body(status: int, caplog: pytest.LogCaptureFixture) -> None:
    marker = "body-" + uuid.uuid4().hex

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"detail": marker, "token": TOKEN})

    ns.init(
        agent_id="a",
        ingest_url=BASE,
        token=TOKEN,
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )
    with caplog.at_level(logging.DEBUG):
        with ns.agent_span():
            pass
        ns.shutdown()
        ns.init(agent_id="a", ingest_url=BASE, token=TOKEN, transport=httpx.MockTransport(handler))
        ns.verify_connection()
        ns.emit_event("com.example.step", {"n": 1})
    text = "\n".join(
        f"{r.getMessage()} {r.__dict__.get('code', '')} {r.exc_text or ''}" for r in caplog.records
    )
    assert "export failed" in text
    assert TOKEN not in text
    assert marker not in text


def test_transport_error_logs_reason_only(caplog: pytest.LogCaptureFixture) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(
            f"cannot reach {request.headers['authorization']}", request=request
        )

    ns.init(
        agent_id="a",
        ingest_url=BASE,
        token=TOKEN,
        max_attempts=1,
        transport=httpx.MockTransport(boom),
    )
    with caplog.at_level(logging.DEBUG):
        with ns.agent_span():
            pass
        ns.shutdown()
    assert caplog.records
    assert all(TOKEN not in r.getMessage() and not r.exc_info for r in caplog.records)
    assert any(getattr(r, "code", None) == "unreachable" for r in caplog.records)


def test_init_errors_do_not_include_the_credential() -> None:
    with pytest.raises(ValueError) as missing:
        ns.init(token=TOKEN, ingest_url="")
    assert TOKEN not in str(missing.value)
    with pytest.raises(ValueError) as cleartext:
        ns.init(token=TOKEN, ingest_url="http://edge.example.test")
    assert TOKEN not in str(cleartext.value)
    with pytest.raises(ValueError) as userinfo:
        ns.init(token=TOKEN, ingest_url="https://user:" + TOKEN + "@edge.example.test")
    assert TOKEN not in str(userinfo.value)


def test_verify_result_has_no_credential_fields() -> None:
    ns.init(
        agent_id="a",
        ingest_url=BASE,
        token=TOKEN,
        transport=httpx.MockTransport(lambda r: httpx.Response(401, json={})),
    )
    check = ns.verify_connection()
    assert TOKEN not in repr(check)
    assert set(vars(check)) == {"ok", "reason", "next_step", "status"}
