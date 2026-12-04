"""Shared helpers for the agent onboarding suite (PRP-79 item 5).

The quickstart snippet is read from ``docs/connectors/quickstart.md`` between marker comments. The
stack tests talk to the compose api on loopback and skip, with the reason shown, when the stack,
an operator token or the dev producer is missing. Nothing here starts or stops compose, and no
credential literal lives in this repository: the dev producer secret is read from the runbook that
documents it, and the operator token comes from ``sbx_demo_check.resolve_token`` (in memory only).
"""

from __future__ import annotations

import importlib.util
import os
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Final

import httpx
import pytest

REPO_ROOT: Final = Path(__file__).resolve().parents[3]
QUICKSTART: Final = REPO_ROOT / "docs" / "connectors" / "quickstart.md"
INGEST_RUNBOOK: Final = REPO_ROOT / "docs" / "runbooks" / "ingest.md"
DEMO_CHECK: Final = REPO_ROOT / "scripts" / "sandbox" / "sbx_demo_check.py"
BEGIN: Final = "<!-- quickstart:begin -->"
END: Final = "<!-- quickstart:end -->"
DEV_PRODUCER_ID: Final = "dev-ingest"
DEV_CUSTOMER: Final = "synthco"
DEV_SOURCE: Final = "dev-source"
DEFAULT_API_URL: Final = "http://127.0.0.1:8000"
ENTITIES_PATH: Final = "/api/v1/catalog/entities"
QUARANTINE_PATH: Final = "/api/v1/admin/quarantine"

_FENCE: Final = re.compile(r"```python\n(.*?)```", re.DOTALL)
_DEV_SECRET: Final = re.compile(r"the secret for that digest is `([^`\s]+)`")


def quickstart_text() -> str:
    return QUICKSTART.read_text(encoding="utf-8")


def extract_snippet(text: str | None = None) -> str:
    """The runnable Python between the markers; exactly one marker pair and one fence."""
    doc = quickstart_text() if text is None else text
    assert doc.count(BEGIN) == 1, "quickstart needs exactly one begin marker"
    assert doc.count(END) == 1, "quickstart needs exactly one end marker"
    start, stop = doc.index(BEGIN), doc.index(END)
    assert start < stop, "quickstart markers are out of order"
    fences = _FENCE.findall(doc[start:stop])
    assert len(fences) == 1, "exactly one python fence between the markers"
    return str(fences[0])


def dev_token() -> str:
    """``<producer id>.<secret>`` for the dev compose producer, built at runtime.

    The secret is read from the runbook that documents it as DEV ONLY; this file never holds it.
    """
    match = _DEV_SECRET.search(INGEST_RUNBOOK.read_text(encoding="utf-8"))
    assert match is not None, "docs/runbooks/ingest.md no longer documents the dev producer secret"
    return DEV_PRODUCER_ID + "." + match.group(1)


def api_url() -> str:
    return (os.environ.get("NS_DEMO_CHECK_API_URL") or DEFAULT_API_URL).rstrip("/")


def load_demo_check() -> ModuleType:
    """Import ``scripts/sandbox/sbx_demo_check.py`` (a script, not a package)."""
    if str(DEMO_CHECK.parent) not in sys.path:
        sys.path.insert(0, str(DEMO_CHECK.parent))
    spec = importlib.util.spec_from_file_location("sbx_demo_check_onboarding", DEMO_CHECK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def require_stack(base: str) -> None:
    """Skip unless the compose api answers ``/readyz`` on loopback (the guard refuses the rest)."""
    demo = load_demo_check()
    try:
        demo.guard_environment(base, dict(os.environ))
    except demo.GuardError as exc:
        pytest.skip(str(exc))
    try:
        httpx.get(base + "/readyz", timeout=5.0)  # any status means the api is up
    except httpx.HTTPError as exc:
        pytest.skip(f"the compose api is not reachable at {base} ({type(exc).__name__})")


def _operator_token(demo: ModuleType) -> tuple[str | None, str]:
    """The operator token, or ``None`` and the guard's refusal text."""
    try:
        return demo.resolve_token(None, dict(os.environ)), ""
    except demo.GuardError as exc:
        return None, str(exc)


def admin_client(base: str) -> Any:
    """An operator-token client for the admin and catalog reads; skips when none can be had."""
    demo = load_demo_check()
    token, refusal = _operator_token(demo)
    if token is None:
        pytest.skip(refusal)
    http = demo.HttpClient(base, token)
    try:
        reply = http.get(demo.DOMAINS_PATH)
    except demo.CheckError as exc:
        http.close()
        pytest.skip(f"the compose api is not reachable: {exc}")
    if reply.status != 200:
        http.close()
        pytest.skip(f"the API refused the operator token ({reply.status})")
    return _ReconnectingClient(http, demo.CheckError)


class _ReconnectingClient:
    """Retry a GET once after a dropped keep-alive connection.

    uvicorn closes an idle keep-alive connection after 5 s. The tests poll on a slower
    cadence (and wait on the snippet subprocess), so the first GET after a pause can land
    on a socket the server already closed (``RemoteProtocolError``). The pool drops that
    connection, so one retry opens a fresh one; a second failure is a real outage.
    """

    def __init__(self, http: Any, check_error: type[Exception]) -> None:
        self._http = http
        self._check_error = check_error

    def __repr__(self) -> str:
        return repr(self._http)

    def get(self, path: str, query: Any = ()) -> Any:
        try:
            return self._http.get(path, query)
        except self._check_error:
            return self._http.get(path, query)

    def close(self) -> None:
        self._http.close()
