"""Issue #497: the API image's uvicorn must be able to serve WebSocket routes.

Plain ``uvicorn`` ships no WebSocket library; without ``websockets`` it logs
"No supported WebSocket library detected" and answers ``/api/v1/realtime/ws`` with 404.
"""

from __future__ import annotations

from uvicorn.config import Config


async def _app(scope, receive, send) -> None:  # pragma: no cover - never invoked
    return None


def test_uvicorn_resolves_a_websocket_protocol_class() -> None:
    config = Config(app=_app, ws="auto")
    config.load()
    assert config.ws_protocol_class is not None
