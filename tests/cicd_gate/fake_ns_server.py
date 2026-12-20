"""A local fake of the three endpoints the Action talks to: the GitHub OIDC token endpoint, the
Entra token endpoint and the NeuroSphere registration check route. Loopback only."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

OIDC_TOKEN = "fake-github-oidc-value-not-a-jwt"
REQUEST_TOKEN = "fake-runner-request-token"
ACCESS_TOKEN = "fake-entra-access-token-not-a-jwt"


FAKE_CHECK_ID = "chk-" + "0" * 32  # the engine's shape: "chk-" + 32 hex digits


def answer(result: str = "pass", exit_code: int = 0, **extra: Any) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "check_id": FAKE_CHECK_ID,
        "result": result,
        "exit_code": exit_code,
        "checks": [
            {
                "check": "registered",
                "status": "pass" if result != "fail" else "fail",
                "reason_code": "registered" if result != "fail" else "not_registered",
                "evidence_ref": None,
            }
        ],
        "decided_at": "2026-12-20T12:00:00Z",
        **extra,
    }


@dataclass
class Behaviour:
    api_status: int = 200
    api_body: Any = field(default_factory=answer)
    api_raw: bytes | None = None
    api_headers: dict[str, str] = field(default_factory=dict)
    token_failures: list[tuple[int, str]] = field(default_factory=list)
    oidc_status: int = 200


@dataclass
class Seen:
    oidc: list[dict[str, Any]] = field(default_factory=list)
    token: list[dict[str, list[str]]] = field(default_factory=list)
    api: list[dict[str, Any]] = field(default_factory=list)


def _handler(behaviour: Behaviour, seen: Seen) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _reply(self, status: int, body: bytes, headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parts = urlsplit(self.path)
            if parts.path == "/oidc":
                seen.oidc.append(
                    {
                        "query": parse_qs(parts.query),
                        "auth": self.headers.get("Authorization"),
                        "accept": self.headers.get("Accept"),
                    }
                )
                body = json.dumps({"value": OIDC_TOKEN}).encode()
                self._reply(behaviour.oidc_status, body)
                return
            self._reply(404, b"{}")

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            path = urlsplit(self.path).path
            if path.endswith("/oauth2/v2.0/token"):
                seen.token.append(parse_qs(raw.decode()))
                if behaviour.token_failures:
                    status, text = behaviour.token_failures.pop(0)
                    self._reply(status, json.dumps({"error_description": text}).encode())
                    return
                body = json.dumps({"token_type": "Bearer", "access_token": ACCESS_TOKEN})
                self._reply(200, body.encode())
                return
            if path == "/api/v1/governance/checks/registration":
                seen.api.append(
                    {"auth": self.headers.get("Authorization"), "body": json.loads(raw)}
                )
                body = (
                    behaviour.api_raw
                    if behaviour.api_raw is not None
                    else json.dumps(behaviour.api_body).encode()
                )
                self._reply(behaviour.api_status, body, behaviour.api_headers)
                return
            self._reply(404, b"{}")

    return Handler


@contextmanager
def fake_server(behaviour: Behaviour) -> Iterator[tuple[str, Seen]]:
    seen = Seen()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(behaviour, seen))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", seen
    finally:
        server.shutdown()
        server.server_close()
