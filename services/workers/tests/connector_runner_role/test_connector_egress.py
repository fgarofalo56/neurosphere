# ruff: noqa: ASYNC109 - httpcore backend and stream signatures carry a timeout parameter
"""EgressGuardedTransport: allowlist, SSRF vetting, pinning, redirects, no socket on refusal."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from typing import Any

import httpcore
import httpx
import pytest
from neurosphere_workers.connector_runner import EgressGuardedTransport, build_http_client
from neurosphere_workers.connector_runner.egress import host_allowed

PUBLIC = "93.184.216.34"
_OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
_REDIRECT = (
    b"HTTP/1.1 302 Found\r\nLocation: https://evil.example.test/steal\r\n"
    b"Content-Length: 0\r\nConnection: close\r\n\r\n"
)
_SAME_HOST_REDIRECT = (
    b"HTTP/1.1 302 Found\r\nLocation: /next\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
)


class FakeStream(httpcore.AsyncNetworkStream):
    def __init__(self, response: bytes, log: list[tuple[str, Any]]) -> None:
        self._data = response
        self._log = log

    async def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        data, self._data = self._data[:max_bytes], self._data[max_bytes:]
        return data

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._log.append(("write", len(buffer)))

    async def aclose(self) -> None:
        return None

    async def start_tls(
        self, ssl_context: Any, server_hostname: str | None = None, timeout: float | None = None
    ) -> httpcore.AsyncNetworkStream:
        self._log.append(("tls", server_hostname))
        return self

    def get_extra_info(self, info: str) -> Any:
        return None


class FakeBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, response: bytes = _OK) -> None:
        self.response = response
        self.log: list[tuple[str, Any]] = []

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        self.log.append(("connect", (host, port)))
        return FakeStream(self.response, self.log)

    async def connect_unix_socket(
        self, path: str, timeout: float | None = None, socket_options: Iterable[Any] | None = None
    ) -> httpcore.AsyncNetworkStream:
        raise AssertionError("no unix sockets")

    async def sleep(self, seconds: float) -> None:
        return None


class FakeResolver:
    def __init__(self, answers: dict[str, Sequence[str]] | None = None) -> None:
        self.answers = answers or {}
        self.calls: list[str] = []

    async def resolve(self, host: str, port: int) -> Sequence[str]:
        self.calls.append(host)
        return self.answers.get(host, [PUBLIC])


def _client(
    backend: FakeBackend, resolver: FakeResolver, hosts: Sequence[str] = ("github.com",)
) -> httpx.AsyncClient:
    transport = EgressGuardedTransport(hosts, resolver=resolver, network_backend=backend)
    return build_http_client(hosts, transport=transport)


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("github.com", True),
        ("api.github.com", True),
        ("API.GitHub.com.", True),
        ("evilgithub.com", False),
        ("api.github.com.evil.test", False),
        ("github.com.evil.test", False),
        ("notgithub.com", False),
        ("com", False),
        ("", False),
        (".github.com", False),
        ("a..github.com", False),
    ],
)
def test_host_match_is_by_label_never_substring(host: str, expected: bool) -> None:
    assert host_allowed(host, ["github.com"]) is expected


async def test_allowed_host_is_pinned_to_the_vetted_address_and_tls_uses_the_hostname() -> None:
    backend = FakeBackend()
    resolver = FakeResolver({"api.github.com": ["93.184.216.34"]})
    async with _client(backend, resolver) as client:
        response = await client.get("https://api.github.com/v1/x")
    assert response.status_code == 200 and response.text == "ok"
    assert ("connect", (PUBLIC, 443)) in backend.log
    assert ("tls", "api.github.com") in backend.log  # SNI/cert name is the original hostname
    assert resolver.calls == ["api.github.com"]


@pytest.mark.parametrize(
    "url",
    [
        "https://evilgithub.com/",
        "https://api.github.com.evil.test/",
        "https://other.test/",
        "http://api.github.com/",
        "https://api.github.com:8443/",
        "https://user:pw@api.github.com/",
        "https://127.0.0.1/",
    ],
)
async def test_refused_requests_do_no_dns_lookup_and_open_no_socket(url: str) -> None:
    backend = FakeBackend()
    resolver = FakeResolver()
    async with _client(backend, resolver) as client:
        with pytest.raises(httpx.TransportError):
            await client.get(url)
    assert backend.log == []
    assert resolver.calls == []


async def test_dns_answering_a_private_address_is_refused_before_any_connection() -> None:
    backend = FakeBackend()
    resolver = FakeResolver({"api.github.com": ["10.0.0.5"]})
    async with _client(backend, resolver) as client:
        with pytest.raises(httpx.TransportError):
            await client.get("https://api.github.com/")
    assert backend.log == []


async def test_any_blocked_address_among_several_refuses_the_target() -> None:
    backend = FakeBackend()
    resolver = FakeResolver({"api.github.com": [PUBLIC, "169.254.169.254"]})
    async with _client(backend, resolver) as client:
        with pytest.raises(httpx.TransportError):
            await client.get("https://api.github.com/")
    assert backend.log == []


async def test_redirect_to_another_host_is_refused_even_when_requested_per_call() -> None:
    backend = FakeBackend(_REDIRECT)
    resolver = FakeResolver()
    async with _client(backend, resolver) as client:
        with pytest.raises(httpx.TransportError):
            await client.get("https://api.github.com/", follow_redirects=True)
    assert [c for c in backend.log if c[0] == "connect"] == [("connect", (PUBLIC, 443))]
    assert resolver.calls == ["api.github.com"]  # the evil host was never resolved


async def test_same_host_redirect_is_returned_not_followed_by_default() -> None:
    backend = FakeBackend(_SAME_HOST_REDIRECT)
    async with _client(backend, FakeResolver()) as client:
        response = await client.get("https://api.github.com/")
    assert response.status_code == 302


async def test_proxy_environment_variables_are_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.invalid:3128")
    backend = FakeBackend()
    async with _client(backend, FakeResolver()) as client:
        response = await client.get("https://api.github.com/")
    assert response.status_code == 200
    assert backend.log[0] == ("connect", (PUBLIC, 443))  # straight to the vetted address


async def test_refused_request_error_text_carries_no_url_or_host() -> None:
    backend = FakeBackend()
    async with _client(backend, FakeResolver()) as client:
        with pytest.raises(httpx.TransportError) as caught:
            await client.get("https://svc:hunter2fake@evilgithub.com/path?token=abc")
    text = str(caught.value) + repr(caught.value)
    assert "hunter2fake" not in text and "evilgithub" not in text and "token=abc" not in text


async def test_changed_dns_answer_builds_a_new_pinned_pool() -> None:
    backend = FakeBackend()
    resolver = FakeResolver({"api.github.com": ["93.184.216.34"]})
    transport = EgressGuardedTransport(["github.com"], resolver=resolver, network_backend=backend)
    async with build_http_client(["github.com"], transport=transport) as client:
        await client.get("https://api.github.com/")
        resolver.answers["api.github.com"] = ["93.184.216.35"]
        await client.get("https://api.github.com/")
    connects = [c[1][0] for c in backend.log if c[0] == "connect"]
    assert connects == ["93.184.216.34", "93.184.216.35"]


async def test_no_request_url_reaches_a_log_at_any_level(caplog: pytest.LogCaptureFixture) -> None:
    client = _client(FakeBackend(), FakeResolver())
    try:
        with caplog.at_level(logging.DEBUG):
            response = await client.get("https://api.github.com/users/user-1234567/x?uid=u-98765")
    finally:
        await client.aclose()
    assert response.status_code == 200
    text = "\n".join(r.getMessage() for r in caplog.records)
    for fragment in ("user-1234567", "u-98765", "api.github.com"):
        assert fragment not in text


async def test_other_httpx_users_still_log(caplog: pytest.LogCaptureFixture) -> None:
    other = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    guarded = _client(FakeBackend(), FakeResolver())
    try:
        with caplog.at_level(logging.INFO, logger="httpx"):
            await other.get("https://elsewhere.example.test/x")
    finally:
        await other.aclose()
        await guarded.aclose()
    assert any("elsewhere.example.test" in r.getMessage() for r in caplog.records)
