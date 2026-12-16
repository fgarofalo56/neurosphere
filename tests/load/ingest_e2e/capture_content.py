"""Content-bearing request bodies for the capture-on profile (PRP-84 item 5, criterion 7).

Plain Python: no locust, no network. The base load scenarios (``profiles/scenarios.py``) send
telemetry with no prompt or response body, so capture has nothing to capture or shed. This module
takes a request built by ``RequestPlanner`` on the CloudEvents path and adds obviously synthetic
prompt and response text to every event.

The shape is the one the ingest edge reads (``ingest/service.py`` ``ingest_events`` calls
``capture.collect`` on each raw CloudEvent before ``drop_body_fields``; ``ingest/capture.py``
``EdgeCapture.collect`` runs ``extract_body_parts``): a ``prompt`` field and a ``response`` field
inside the CloudEvent ``data`` object. ``prompt`` maps to the prompt part and ``response`` to the
response part (``neurosphere_core/interactions/capture.py`` ``_PROMPT_NAMES`` and
``_RESPONSE_NAMES``). The edge removes both fields from the telemetry event itself, so the event
is still validated, accepted and published whether or not capture ran.

OTLP spans are not used. Since PRP-111 the OTLP mapping stamps a domain only from the resource
attribute ``neurosphere.domain_id`` (own cloud and customer only), which the base load
scenarios do not set, so OTLP spans here would never match a domain-scoped policy.
"""

from __future__ import annotations

import json
import re
from typing import Any, Final

from profiles.scenarios import EVENTS_PATH, Request, RequestPlanner

#: Request-body fields the capture extractor reads, inside each CloudEvent ``data``.
PROMPT_FIELD: Final = "prompt"
RESPONSE_FIELD: Final = "response"
PROMPT_TEXT: Final = "synthetic load prompt"
RESPONSE_TEXT: Final = "synthetic load response"
#: Every captured string must match this: fixed words plus a counter, nothing else.
SYNTHETIC_CONTENT: Final = re.compile(r"^synthetic load (prompt|response) \d{6}$")
#: Content-bearing scenarios, in rotation: the hot-key scenario puts every event in the hot load
#: domain (the one with a capture policy), the skewed one spreads events over the other domains
#: (no policy, so nothing is captured for them).
CAPTURE_SCENARIOS: Final = ("hot_key", "hot_key", "hot_key", "baseline_skew")


def synthetic_prompt(number: int) -> str:
    return f"{PROMPT_TEXT} {number:06d}"


def synthetic_response(number: int) -> str:
    return f"{RESPONSE_TEXT} {number:06d}"


def add_content(body: bytes, *, start: int) -> tuple[bytes, int]:
    """Add synthetic prompt and response text to every CloudEvent in a batch body.

    Returns the new body and the next free counter. Items that are not objects with a ``data``
    object are left as they are.
    """
    events = json.loads(body)
    number = start
    if isinstance(events, list):
        for event in events:
            data: Any = event.get("data") if isinstance(event, dict) else None
            if isinstance(data, dict):
                data[PROMPT_FIELD] = synthetic_prompt(number)
                data[RESPONSE_FIELD] = synthetic_response(number)
                number += 1
    return json.dumps(events).encode("utf-8"), number


class CaptureRequestPlanner:
    """Wraps a ``RequestPlanner``: same producers, auth and request shape, plus content."""

    def __init__(self, planner: RequestPlanner) -> None:
        self._planner = planner
        self._requests = 0
        self._content_counter = 1

    @property
    def planner(self) -> RequestPlanner:
        return self._planner

    def next_scenario(self) -> str:
        scenario = CAPTURE_SCENARIOS[self._requests % len(CAPTURE_SCENARIOS)]
        self._requests += 1
        return scenario

    def build(self, scenario: str) -> Request:
        if scenario not in CAPTURE_SCENARIOS:
            raise ValueError(f"{scenario!r} is not a content-bearing scenario")
        request = self._planner.build(scenario)
        if request.path != EVENTS_PATH:  # pragma: no cover - guarded by CAPTURE_SCENARIOS
            raise ValueError("content is only added to CloudEvents batches")
        body, self._content_counter = add_content(request.body, start=self._content_counter)
        return Request(
            scenario=request.scenario,
            path=request.path,
            content_type=request.content_type,
            body=body,
            producer=request.producer,
            domains=request.domains,
            agents=request.agents,
        )


def is_synthetic_content(text: str) -> bool:
    """True when ``text`` is exactly a generated synthetic prompt or response."""
    return SYNTHETIC_CONTENT.fullmatch(text) is not None


def iter_content_strings(body: bytes) -> list[str]:
    """Every prompt and response string in a batch body (for tests and evidence checks)."""
    out: list[str] = []
    for event in json.loads(body):
        data = event.get("data", {})
        for name in (PROMPT_FIELD, RESPONSE_FIELD):
            if name in data:
                out.append(data[name])
    return out
