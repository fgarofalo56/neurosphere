from __future__ import annotations

import gzip

import pytest

from .conftest import (
    EVENTS,
    JSON,
    METRICS,
    STRUCTURED,
    TRACES,
    Harness,
    event_body,
    metrics_body,
    post,
    traces_body,
)


@pytest.mark.parametrize(
    ("path", "body", "ctype"),
    [
        (TRACES, traces_body(), JSON),
        (METRICS, metrics_body(), JSON),
        (EVENTS, event_body(), STRUCTURED),
        ("/v1/ingest/otlp/traces", traces_body(), JSON),
    ],
)
def test_gzip_accepted_on_every_route(harness: Harness, path: str, body: bytes, ctype: str) -> None:
    resp = post(harness, path, gzip.compress(body), ctype, "gzip")
    assert resp.status_code == 202, resp.text


def test_gzip_publishes_same_as_identity(harness: Harness) -> None:
    body = event_body()
    plain = post(harness, EVENTS, body, STRUCTURED, None)
    zipped = post(harness, EVENTS, gzip.compress(body), STRUCTURED, "gzip")
    assert plain.status_code == zipped.status_code == 202, zipped.text
    assert plain.json() == zipped.json()


@pytest.mark.parametrize("header", ["GZIP", "Gzip", "  gzip  "])
def test_gzip_header_is_case_insensitive_and_trimmed(harness: Harness, header: str) -> None:
    resp = post(harness, TRACES, gzip.compress(traces_body()), JSON, header)
    assert resp.status_code == 202


@pytest.mark.parametrize("header", [None, "identity", "IDENTITY"])
def test_identity_still_accepted(harness: Harness, header: str | None) -> None:
    resp = post(harness, TRACES, traces_body(), JSON, header)
    assert resp.status_code == 202


def test_authorization_still_checked_first(harness: Harness) -> None:
    resp = harness.client.post(
        TRACES,
        content=gzip.compress(traces_body()),
        headers={"content-type": JSON, "content-encoding": "gzip"},
    )
    assert resp.status_code == 401
