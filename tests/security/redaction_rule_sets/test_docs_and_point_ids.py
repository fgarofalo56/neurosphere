"""Issue 483: docs addresses and aggregate point ids stay readable in tool results.

Both directions: the exact shapes survive, and nothing that only looks like one does. A
credential inside a docs address is masked as everywhere else.
"""

from __future__ import annotations

import json
import random
import uuid
from typing import Any, Final

import pytest
from neurosphere_api.copilot.redaction import redact_for_storage
from neurosphere_core.aggregates.models import aggregate_doc_id
from neurosphere_core.copilot.models import ConversationTurn, ModelRequest, redact_request
from neurosphere_core.copilot.models.redaction import redact_text
from neurosphere_core.copilot.retrieval.docs import DocsCorpus
from neurosphere_core.notifications.message import MAX_TITLE_LENGTH, safe_title

BASE: Final = "https://docs.example.test/neurosphere/"
PAGES: Final = (
    "runbooks/content-classification/#measured-precision-and-recall-of-each-detector",
    "adr/0002-stack-pins/#python-and-frontend-toolchain-versions-in-this-repository",
    "runbooks/hosted-upgrade-and-rollback/index.html",
    "evidence/G07/restore-drill-results-and-known-limitations/",
    "PRPs/prp-101-sensitive-information-detectors-and-redaction/",
    "reference/api/#ns_copilot_docs_base_url_and_the_published_site_address",
)
_KEY_CHARS: Final = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"


def _canary(seed: int, size: int, alphabet: str = _KEY_CHARS) -> str:
    return "".join(random.Random(f"483:{seed}").choices(alphabet, k=size))


def _point_id(series: str = "agent:invoice-helper") -> str:
    return aggregate_doc_id("contoso", "retail", "subject", "hour", "2026-12-01T00:00:00Z", series)


# --- kept ----------------------------------------------------------------------------------


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("template", ["{}", '{{"url": "{}", "n": 1}}', "see {}.", "[page]({})"])
def test_docs_addresses_survive_in_a_tool_result(page: str, template: str) -> None:
    text = template.format(BASE + page)
    assert redact_text(text, docs_base_url=BASE) == text
    assert redact_text(text, docs_base_url=BASE.rstrip("/")) == text


def test_point_ids_survive_everywhere() -> None:
    ids = [_point_id(f"agent:a{i}") for i in range(50)]
    text = json.dumps({"point_ids": ids})
    assert redact_text(text) == text


def test_the_real_docs_corpus_survives(tmp_path: Any) -> None:
    page = tmp_path / "runbooks" / "restore-the-interaction-store-from-a-regional-backup"
    page.mkdir(parents=True)
    anchor = "steps-to-restore-the-encrypted-interaction-content-and-its-index"
    page.joinpath("index.html").write_text(
        f'<article><h1>Restore</h1><h2 id="{anchor}">Steps</h2><p>Restore the store.</p></article>',
        encoding="utf-8",
    )
    corpus = DocsCorpus.load(tmp_path, BASE)
    urls = [p.url for p in corpus.search("restore store", 5)]
    assert any(url.endswith(anchor) for url in urls)
    for url in urls:
        assert redact_text(url, docs_base_url=BASE) == url


def test_the_adapter_pass_keeps_them_in_tool_turns_only() -> None:
    url = BASE + PAGES[0]
    content = json.dumps({"url": url, "point": _point_id()})
    turns = (
        ConversationTurn(role="user", content=url),
        ConversationTurn(role="tool", content=content, tool_call_id="c1"),
    )
    request = ModelRequest(system="s", turns=turns, docs_base_url=BASE)
    out = redact_request(request)
    assert out.turns[1].content == content
    assert "[credential]" in out.turns[0].content
    without = redact_request(request.model_copy(update={"docs_base_url": None}))
    assert "[credential]" in without.turns[1].content


# --- masked --------------------------------------------------------------------------------


def _hostile_addresses() -> dict[str, tuple[str, str]]:
    """Text and the part of it that must not survive."""
    long_key = _canary(1, 48)
    hex_key = _canary(2, 48, "0123456789abcdef")
    split_key = "-".join(_canary(i, 8) for i in range(10, 16))
    guid = str(uuid.UUID(int=random.Random(483).getrandbits(128), version=4))
    password = _canary(3, 24)
    host = BASE.removeprefix("https://")
    path = "runbooks/content-classification-and-redaction-of-captures/"
    aws = "AK" + "IA" + _canary(4, 16, "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
    github = "gh" + "p_" + _canary(5, 36)
    return {
        "key in a segment": (f"{BASE}{path}{long_key}/", long_key),
        "hex key in a segment": (f"{BASE}{path}{hex_key}/", hex_key),
        "key in the anchor": (f"{BASE}{path}#{long_key}", long_key),
        "key split by hyphens": (f"{BASE}{path}{split_key}/", split_key),
        "guid in the path": (f"{BASE}{path}{guid}/", guid),
        "userinfo": (f"https://reader:{password}@{host}{path}", password),
        "token query": (f"{BASE}{path}?tok" + f"en={password}", password),
        "signature query": (f"{BASE}{path}?sv=1&si" + f"g={password}", password),
        "opaque query": (f"{BASE}{path}?x={long_key}", long_key),
        "aws key in the path": (f"{BASE}{path}{aws}/", aws),
        "github token in the anchor": (f"{BASE}{path}#{github}", github),
        "key glued before": (f"{long_key}{BASE}{path}", long_key),
        "key after a comma": (f"{BASE}{path},{long_key}", long_key),
    }


@pytest.mark.parametrize("name", sorted(_hostile_addresses()))
def test_a_credential_in_a_docs_address_is_masked(name: str) -> None:
    text, secret = _hostile_addresses()[name]
    out = redact_text(f"see {text} now", docs_base_url=BASE)
    survivors = [secret[i : i + 8] for i in range(len(secret) - 7) if secret[i : i + 8] in out]
    assert not survivors, name


@pytest.mark.parametrize(
    "origin",
    [
        "https://docs.example.test.evil.example/neurosphere/",
        "https://docs.example.test/other/",
        "http://docs.example.test/neurosphere/",
        "https://elsewhere.example/neurosphere/",
        "/",
    ],
)
def test_another_origin_is_not_exempt(origin: str) -> None:
    text = origin + PAGES[0]
    assert redact_text(text, docs_base_url=BASE) == redact_text(text)
    assert "[credential]" in redact_text(text, docs_base_url=BASE)


def test_an_address_over_the_length_bound_is_not_exempt() -> None:
    text = BASE + "words-in-a-path/" * 40
    assert "[credential]" in redact_text(text, docs_base_url=BASE)


def test_only_the_exact_point_id_shape_is_exempt() -> None:
    good = _point_id()
    body = good.removeprefix("agg-")
    for near in (
        body,
        "agg_" + body,
        "xagg-" + body,
        good + "0",
        good[:-1] + "g",
        "agg-" + body.upper(),
        good + "/" + body,
        "key/" + good,
        good + "==",
    ):
        assert "[credential]" in redact_text(near), near[:4]


# --- redact first, cap after -----------------------------------------------------------------


def _straddling(cap: int) -> list[tuple[str, str]]:
    aws = "AK" + "IA" + _canary(6, 16, "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
    opaque = _canary(7, 64)
    secrets = (aws, opaque)
    return [
        ("x " * ((cap - before) // 2) + secret + " tail", secret)
        for secret in secrets
        for before in (4, 8, 12, 16)
    ]


def test_a_secret_across_the_storage_cap_leaves_nothing() -> None:
    for text, secret in _straddling(400):
        out = redact_for_storage(text, key=None, max_chars=400)
        assert len(out) <= 400
        assert secret[:4] not in out


def test_a_secret_across_the_title_cap_leaves_nothing() -> None:
    for text, secret in _straddling(MAX_TITLE_LENGTH):
        out = safe_title(text)
        assert len(out) <= MAX_TITLE_LENGTH
        assert secret[:4] not in out
