"""Local notification sink for the north-star demo (PRP-109 item 1). Standard library only.

    python server.py --dir /data --host 0.0.0.0 --port 8099

Accepts any ``POST`` and writes each delivery as one JSON file in ``--dir``:
``{"seq", "received_at", "path", "headers", "body", "json"}``. Authorization-bearing headers are
dropped before anything is written (``authorization``, ``proxy-authorization``, ``cookie``,
``x-api-key``), so a signed-header or bearer value can never reach the volume. ``GET /deliveries``
returns every stored delivery (oldest first) for checks; ``GET /healthz`` answers ``ok``.

This is a development receiver: plain HTTP, no authentication, bound by compose to the compose
network (and optionally ``127.0.0.1``). It is never a production endpoint and refuses bodies over
1 MiB. The file is also runnable by path inside the container (no package imports).
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

MAX_BODY_BYTES = 1_048_576
DROPPED_HEADERS = frozenset({"authorization", "proxy-authorization", "cookie", "x-api-key"})
DEFAULT_PORT = 8099


class SinkServer(ThreadingHTTPServer):
    """``ThreadingHTTPServer`` that owns the delivery directory and the sequence counter."""

    daemon_threads = True

    def __init__(self, address: tuple[str, int], directory: Path) -> None:
        super().__init__(address, _Handler)
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._seq = len(list(directory.glob("*.json")))

    def store(self, record: dict[str, Any]) -> str:
        """Write one delivery atomically (temp file then rename); returns the file name."""
        with self._lock:
            self._seq += 1
            record["seq"] = self._seq
            name = f"{self._seq:06d}-{uuid.uuid4().hex[:8]}.json"
            final = self.directory / name
            partial = self.directory / (name + ".part")
            partial.write_text(json.dumps(record, sort_keys=True, indent=2), encoding="utf-8")
            os.replace(partial, final)
        return name

    def deliveries(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for path in sorted(self.directory.glob("*.json")):
            try:
                items.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue  # a file mid-rename or damaged is skipped, never fatal
        return items


class _Handler(BaseHTTPRequestHandler):
    server: SinkServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        return  # request lines can carry paths only, but the sink stays silent by design

    def _reply(self, status: int, payload: Any) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            self._reply(200, {"status": "ok"})
        elif path == "/deliveries":
            items = self.server.deliveries()
            self._reply(200, {"count": len(items), "items": items})
        else:
            self._reply(404, {"error": "not_found"})

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._reply(400, {"error": "bad_length"})
            return
        if length < 0 or length > MAX_BODY_BYTES:
            self._reply(413, {"error": "too_large"})
            return
        raw = self.rfile.read(length)
        text = raw.decode("utf-8", errors="replace")
        try:
            parsed: Any = json.loads(text)
        except ValueError:
            parsed = None
        headers = {
            name.lower(): value
            for name, value in self.headers.items()
            if name.lower() not in DROPPED_HEADERS
        }
        name = self.server.store(
            {
                "received_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "path": self.path.split("?", 1)[0],
                "headers": headers,
                "body": text,
                "json": parsed,
            }
        )
        self._reply(202, {"stored": name})


def make_server(directory: Path, host: str = "127.0.0.1", port: int = 0) -> SinkServer:
    """A bound (not yet serving) sink; ``port=0`` picks an ephemeral port."""
    return SinkServer((host, port), directory)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="North-star local notification sink.")
    parser.add_argument("--dir", type=Path, required=True, help="delivery directory (a volume)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    server = make_server(args.dir, args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
