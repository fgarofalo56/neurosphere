"""PRP-111: secrets are never stored, whichever source the content comes from.

Runtime-generated credentials of 16, 512, 600 and 5000 characters, in five forms (a bare labelled
value, JSON, JSON inside a JSON string, a chained label and a command-line flag), go through each
source with capture ON. Nothing of any of them (the value, its sha256, any 8-character piece) may
be in the stored content, the index, the encrypted blobs, the audit chain, the hub messages, the
HTTP answers, the SDK wire or any log record.

Documented limit (PRP-111 item 1c, not asserted): an unquoted value that starts with ``{`` or
``[`` directly after a label reads as a structure, not a value. The values here start with a
letter.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import string
from pathlib import Path
from typing import Final

import pytest

from . import source_rig as r

SIZES: Final = (16, 512, 600, 5000)
FORMS: Final = ("bare", "json", "json_in_json", "chain", "flag")
_LABEL: Final = "pass" + "word"
_CHAIN: Final = "client" + "_" + "sec" + "ret"
_ALNUM: Final = string.ascii_letters + string.digits
#: Pieces of this length or longer must not survive.
PIECE: Final = 8


def _value(size: int) -> str:
    return secrets.choice(string.ascii_lowercase) + "".join(
        secrets.choice(_ALNUM) for _ in range(size - 1)
    )


def _text(form: str, value: str) -> str:
    body = json.dumps({_LABEL: value, "n": 1})
    texts = {
        "bare": f"please use {_LABEL}: {value} then continue",
        "json": body,
        "json_in_json": json.dumps({"arguments": body}),
        "chain": f"{_LABEL}: {_CHAIN} = {value} then continue",
        "flag": f'deploy --{_LABEL} "{value}" --verbose',
    }
    return texts[form]


def _pieces(text: str) -> set[str]:
    return {text[i : i + PIECE] for i in range(len(text) - PIECE + 1)}


def _residue(haystack: str, value: str) -> int:
    """How many forms of ``value`` survive in ``haystack``: 8-character pieces plus sha256."""
    found = len(_pieces(value) & _pieces(haystack))
    digest = hashlib.sha256(value.encode()).hexdigest()
    return found + (digest in haystack) + (digest[:16] in haystack)


async def _send(
    source: str, edge: r.Edge, cases: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> list[str]:
    """One interaction per case through ``source``; the SDK outcome reasons (others: empty)."""
    reasons: list[str] = []
    if source == "sdk":
        with r.sdk_session(edge, monkeypatch):
            for _tag, text in cases:
                outcome = await r.sdk_capture(f"{r.trace_hex()}:{r.span_hex()}", prompt=text)
                reasons.append(outcome.reason)
    elif source == "otlp_tool":
        spans = [r.tool_span(text, None) for _tag, text in cases]
        response = await edge.post("/otlp/traces", r.traces_doc(spans, domain=edge.domain))
        assert response.status_code == 202, response.status_code
        assert response.json()["accepted"] == len(cases)
    else:
        for _tag, text in cases:
            r.assert_accepted(
                await edge.post("/interactions", r.gateway_pair(edge, {"prompt": text}))
            )
    return reasons


def test_the_residue_check_sees_pieces_and_digests() -> None:
    """Guard against a blind check: a piece, a digest and the whole value are all found."""
    value = _value(600)
    digest = hashlib.sha256(value.encode()).hexdigest()
    assert _residue(f"x {value} y", value) > 0
    assert _residue(f"x {value[100:108]} y", value) == 1
    assert _residue(f"x {digest} y", value) > 0
    assert _residue("x [[ns-redacted:password_assignment]] y", value) == 0


@pytest.mark.parametrize("source", r.SOURCES)
async def test_no_credential_of_any_length_or_form_is_stored_or_echoed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    edge = await r.make_edge(tmp_path, monkeypatch, kind=r.SOURCE_KIND[source])
    values: list[tuple[str, str]] = []
    cases: list[tuple[str, str]] = []
    for size in SIZES:
        for form in FORMS:
            value = _value(size)
            tag = f"{form}/{size}"
            values.append((tag, value))
            cases.append((tag, _text(form, value)))

    with r.recording_all_logs(monkeypatch) as records:
        reasons = await _send(source, edge, cases, monkeypatch)
        _result, sinks = await r.run_worker(edge.published)
        audit = await edge.audit_records()

    # Non-vacuity: every case was captured, through this source's capture path.
    if source == "sdk":
        assert reasons == ["captured"] * len(cases)
    stored = await edge.stored_contents()
    assert len(stored) == len(cases)
    assert all("[[ns-redacted:" in text for text in stored)
    assert len(audit) == len(cases)

    sinks_text = {
        "stored content": "\n".join(stored),
        "an index document": json.dumps(edge.documents),
        "an encrypted blob": b"\n".join(edge.blobs.values()).decode("latin-1"),
        "the audit chain": json.dumps([a.model_dump(mode="json") for a in audit]),
        "a hub message": "\n".join(raw.decode() for raw in edge.published),
        "the worker ledger": "\n".join(e.model_dump_json() for e in sinks.ledger.effects.values()),
        "an HTTP answer": "\n".join(edge.responses),
        "the SDK wire": edge.wire_text(),
        "a log record": "\n".join(r.record_text(record) for record in records),
    }
    failures: list[str] = []
    for where, haystack in sinks_text.items():
        for tag, value in values:
            if _residue(haystack, value):
                failures.append(f"{tag} in {where}")  # case and sink names only, never a value
    assert failures == []
