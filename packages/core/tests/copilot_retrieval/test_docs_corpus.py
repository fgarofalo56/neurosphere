"""PRP-80 item 1: docs corpus built from a built-site directory with lexical BM25."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from neurosphere_core.copilot.retrieval import (
    MAX_CORPUS_BYTES,
    MAX_DOC_CHUNKS,
    DocsCorpus,
    DocsCorpusError,
    tokenize,
)

FIXTURE = Path(__file__).parent / "fixtures" / "docs_site"
BASE = "https://docs.example.invalid/neurosphere/"
FIXED = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _page(title: str, body: str) -> str:
    return (
        f"<html><head><title>{title}</title></head><body><article>"
        f"<h1 id='t'>{title}</h1><p>{body}</p></article></body></html>"
    )


def _load() -> DocsCorpus:
    return DocsCorpus.load(FIXTURE, BASE, clock=lambda: FIXED)


def test_load_fixture_and_clock() -> None:
    corpus = _load()
    assert corpus.built_at == FIXED
    assert corpus.passage_count >= 5
    assert corpus.truncated is False
    assert corpus.bytes_read > 0
    assert MAX_DOC_CHUNKS == 5000
    assert MAX_CORPUS_BYTES == 20_000_000


def test_default_clock_is_utc() -> None:
    assert DocsCorpus.load(FIXTURE, BASE).built_at.tzinfo is not None


def test_register_a_producer_ranks_runbook_first_with_anchor_url() -> None:
    hits = _load().search("register a producer", 5)
    assert hits
    top = hits[0]
    assert top.url.startswith(BASE + "runbooks/register-producer/#")
    assert top.url.endswith(("#steps", "#register-a-producer"))
    assert top.score > 0
    assert top.passage_id.startswith("doc:")
    assert len(top.text) <= 1200
    assert all(h.url.startswith(BASE + "runbooks/register-producer/") for h in hits[:2])
    scores = [h.score for h in hits]
    assert scores == sorted(scores, reverse=True)


def test_chrome_404_and_non_html_are_not_indexed() -> None:
    corpus = _load()
    assert corpus.search("navchrome", 5) == []
    assert corpus.search("footerchrome", 5) == []
    assert corpus.search("secretchrome", 5) == []
    assert corpus.search("lookalike", 5) == []
    assert corpus.search("ignored", 5) == []


def test_missing_dir(tmp_path: Path) -> None:
    with pytest.raises(DocsCorpusError) as exc:
        DocsCorpus.load(tmp_path / "nope", BASE)
    assert exc.value.reason == "docs_corpus_missing"
    afile = tmp_path / "f.html"
    afile.write_text("x", encoding="utf-8")
    with pytest.raises(DocsCorpusError) as exc2:
        DocsCorpus.load(afile, BASE)
    assert exc2.value.reason == "docs_corpus_missing"


def test_empty_dir_and_non_html_only(tmp_path: Path) -> None:
    with pytest.raises(DocsCorpusError) as exc:
        DocsCorpus.load(tmp_path, BASE)
    assert exc.value.reason == "docs_corpus_empty"
    (tmp_path / "a.txt").write_text("register a producer", encoding="utf-8")
    (tmp_path / "b.md").write_text("# register a producer", encoding="utf-8")
    with pytest.raises(DocsCorpusError) as exc2:
        DocsCorpus.load(tmp_path, BASE)
    assert exc2.value.reason == "docs_corpus_empty"


def test_path_escape_without_symlinks_is_never_read(tmp_path: Path) -> None:
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text(_page("Inside", "insideword"), encoding="utf-8")
    outside = tmp_path / "site-evil"
    outside.mkdir()
    (outside / "x.html").write_text(_page("Out", "outsideword"), encoding="utf-8")
    # a `..` component in the given path resolves to the same site root
    corpus = DocsCorpus.load(site / ".." / "site", BASE)
    assert corpus.search("insideword", 5)
    assert corpus.search("outsideword", 5) == []


def test_symlinks_are_never_read(tmp_path: Path) -> None:
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text(_page("Inside", "insideword"), encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.html").write_text(_page("Secret", "outsideword"), encoding="utf-8")
    try:
        os.symlink(outside / "secret.html", site / "link.html")
        os.symlink(outside, site / "linkdir", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this OS or account")
    corpus = DocsCorpus.load(site, BASE)
    assert corpus.search("insideword", 5)
    assert corpus.search("outsideword", 5) == []


def test_chunk_cap_sets_truncated(tmp_path: Path) -> None:
    for i in range(6):
        (tmp_path / f"p{i}.html").write_text(_page(f"Page{i}", f"word{i}"), encoding="utf-8")
    corpus = DocsCorpus.load(tmp_path, BASE, max_chunks=3)
    assert corpus.passage_count == 3
    assert corpus.truncated is True


def test_byte_cap_sets_truncated(tmp_path: Path) -> None:
    for i in range(4):
        (tmp_path / f"p{i}.html").write_text(_page(f"Page{i}", f"word{i}"), encoding="utf-8")
    one = (tmp_path / "p0.html").stat().st_size
    corpus = DocsCorpus.load(tmp_path, BASE, max_bytes=one * 2)
    assert corpus.passage_count == 2
    assert corpus.bytes_read == one * 2
    assert corpus.truncated is True


def test_byte_cap_first_file_too_big_is_empty(tmp_path: Path) -> None:
    (tmp_path / "p.html").write_text(_page("Big", "word"), encoding="utf-8")
    with pytest.raises(DocsCorpusError) as exc:
        DocsCorpus.load(tmp_path, BASE, max_bytes=5)
    assert exc.value.reason == "docs_corpus_empty"


def test_long_section_is_split_and_bounded(tmp_path: Path) -> None:
    (tmp_path / "p.html").write_text(_page("Long", "alpha " * 1000), encoding="utf-8")
    corpus = DocsCorpus.load(tmp_path, BASE)
    hits = corpus.search("alpha", 20)
    assert len(hits) > 1
    assert all(len(h.text) <= 1200 for h in hits)
    assert len({h.passage_id for h in hits}) == len(hits)


@pytest.mark.parametrize(
    "term",
    [
        '"foo" OR 1=1',
        "title:*",
        "<script>alert(1)</script>",
        "../../etc/passwd",
        "'; DROP TABLE docs; --",
        "a" * 300,
        "(((",
        "~*?",
    ],
)
def test_injection_shaped_terms_only_tokenize(term: str) -> None:
    corpus = _load()
    hits = corpus.search(term, 5)
    assert isinstance(hits, list)
    assert all(h.score > 0 for h in hits)


def test_term_is_only_tokenized() -> None:
    assert tokenize('"foo" OR 1=1') == ["foo", "1", "1"]
    assert tokenize("title:*") == ["title"]
    assert tokenize("../../etc/passwd") == ["etc", "passwd"]
    assert tokenize("<script>") == ["script"]
    assert tokenize("***") == []


@pytest.mark.parametrize("term", ["", "   ", "!!!", "***", "a the of"])
def test_empty_or_punctuation_terms_return_nothing(term: str) -> None:
    assert _load().search(term, 5) == []


def test_limit_is_clamped(tmp_path: Path) -> None:
    for i in range(30):
        (tmp_path / f"p{i:02d}.html").write_text(_page(f"Page{i}", "shared"), encoding="utf-8")
    corpus = DocsCorpus.load(tmp_path, BASE)
    assert len(corpus.search("shared", 1000)) == 20
    assert len(corpus.search("shared", 0)) == 1
    assert len(corpus.search("shared", -4)) == 1


def test_determinism_and_tie_break_by_passage_id(tmp_path: Path) -> None:
    for i in range(5):
        (tmp_path / f"p{i}.html").write_text(_page("Same", "tiebreak"), encoding="utf-8")
    a = DocsCorpus.load(tmp_path, BASE).search("tiebreak", 20)
    b = DocsCorpus.load(tmp_path, BASE).search("tiebreak", 20)
    assert a == b
    ids = [h.passage_id for h in a]
    assert ids == sorted(ids)
    assert _load().search("register a producer", 5) == _load().search("register a producer", 5)
