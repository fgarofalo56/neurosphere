"""Docs corpus built ONLY from a built MkDocs site directory (HTML files).

Nothing here reads the repository tree or the network. Only regular ``*.html`` files that
resolve inside the site directory are read; symlinks (files and directories) are skipped.
Retrieval is local lexical BM25. The search term is untrusted model text: it is tokenized
and scored, never evaluated, compiled or passed to a query syntax.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path

MAX_DOC_CHUNKS = 5000
MAX_CORPUS_BYTES = 20_000_000
MAX_PASSAGE_CHARS = 1200
MAX_SEARCH_LIMIT = 20

_SKIP_TAGS = frozenset(
    {"script", "style", "nav", "header", "footer", "template", "svg", "button", "form", "noscript"}
)
_VOID_TAGS = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
)
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how i in is it its me of on or "
    "that the this to was what when where which who why will with you your we our".split()
)
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_SKIP_FILES = frozenset({"404.html"})
_SKIP_DIRS = frozenset({"search"})


class DocsCorpusError(Exception):
    """The docs corpus could not be built; ``reason`` is a closed machine-readable code."""

    def __init__(self, reason: str, message: str = "") -> None:
        super().__init__(message or reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class DocsPassage:
    """One retrievable passage and the published docs URL it came from."""

    passage_id: str
    title: str
    heading: str
    url: str
    text: str
    score: float = 0.0


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens, stopwords removed, trailing plural 's' stripped."""
    out: list[str] = []
    for tok in _TOKEN_RE.findall(text.lower()):
        if tok in _STOPWORDS:
            continue
        if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
            tok = tok[:-1]
        out.append(tok)
    return out


class _Section:
    __slots__ = ("anchor", "heading", "parts")

    def __init__(self, heading: str, anchor: str) -> None:
        self.heading = heading
        self.anchor = anchor
        self.parts: list[str] = []


class _PageParser(HTMLParser):
    def __init__(self, *, article_only: bool) -> None:
        super().__init__(convert_charrefs=True)
        self._article_only = article_only
        self._stack: list[str] = []
        self._skip = 0
        self._article = 0
        self._in_title = False
        self._title_parts: list[str] = []
        self._in_heading = False
        self._heading_parts: list[str] = []
        self._heading_anchor = ""
        self.h1 = ""
        self.sections: list[_Section] = [_Section("", "")]

    @property
    def title(self) -> str:
        return " ".join("".join(self._title_parts).split())

    def _capturing(self) -> bool:
        if self._skip:
            return False
        return self._article > 0 if self._article_only else True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self._in_title = True
        if tag in _VOID_TAGS:
            return
        self._stack.append(tag)
        if tag in _SKIP_TAGS:
            self._skip += 1
        if tag == "article":
            self._article += 1
        if tag in _HEADINGS and self._capturing():
            self._in_heading = True
            self._heading_parts = []
            self._heading_anchor = dict(attrs).get("id") or ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in _VOID_TAGS or tag not in self._stack:
            return
        while self._stack:
            top = self._stack.pop()
            if top in _SKIP_TAGS:
                self._skip -= 1
            if top == "article":
                self._article -= 1
            if top in _HEADINGS and self._in_heading:
                self._finish_heading(top)
            if top == tag:
                break

    def _finish_heading(self, tag: str) -> None:
        self._in_heading = False
        text = " ".join("".join(self._heading_parts).replace("¶", "").split())
        if tag == "h1" and not self.h1:
            self.h1 = text
        self.sections.append(_Section(text, self._heading_anchor))

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
            return
        if not self._capturing():
            return
        if self._in_heading:
            self._heading_parts.append(data)
        else:
            self.sections[-1].parts.append(data)


def _split_body(body: str) -> list[str]:
    """Split a section body into pieces of at most MAX_PASSAGE_CHARS characters."""
    pieces: list[str] = []
    current: list[str] = []
    length = 0
    for word in body.split(" "):
        word = word[:MAX_PASSAGE_CHARS]
        extra = len(word) + (1 if current else 0)
        if current and length + extra > MAX_PASSAGE_CHARS:
            pieces.append(" ".join(current))
            current, length = [], 0
            extra = len(word)
        current.append(word)
        length += extra
    if current:
        pieces.append(" ".join(current))
    return pieces


def _page_url(base_url: str, rel_posix: str) -> str:
    rel = rel_posix
    if rel == "index.html":
        rel = ""
    elif rel.endswith("/index.html"):
        rel = rel[: -len("index.html")]
    return base_url.rstrip("/") + "/" + rel


def _passages_from_html(html: str, rel_posix: str, url: str) -> list[DocsPassage]:
    parser = _PageParser(article_only="<article" in html)
    parser.feed(html)
    parser.close()
    page_title = parser.h1 or parser.title
    passages: list[DocsPassage] = []
    for section in parser.sections:
        body = " ".join("".join(section.parts).replace("¶", "").split())
        if not body:
            continue
        section_url = f"{url}#{section.anchor}" if section.anchor else url
        for index, piece in enumerate(_split_body(body)):
            digest = hashlib.sha256(f"{rel_posix}#{section.anchor}#{index}".encode()).hexdigest()
            passages.append(
                DocsPassage(
                    passage_id=f"doc:{digest[:16]}",
                    title=page_title,
                    heading=section.heading,
                    url=section_url,
                    text=piece,
                )
            )
    return passages


class DocsCorpus:
    """In-memory BM25 index over passages from a built site directory."""

    _K1 = 1.5
    _B = 0.75

    def __init__(
        self,
        passages: list[DocsPassage],
        *,
        built_at: datetime,
        truncated: bool = False,
        bytes_read: int = 0,
    ) -> None:
        self._passages = passages
        self.built_at = built_at
        self.truncated = truncated
        self.bytes_read = bytes_read
        self._tfs: list[Counter[str]] = []
        self._lens: list[int] = []
        df: Counter[str] = Counter()
        for p in passages:
            tokens = tokenize(f"{p.title} {p.heading} {p.text}")
            tf = Counter(tokens)
            self._tfs.append(tf)
            self._lens.append(len(tokens))
            df.update(tf.keys())
        n = len(passages)
        self._avgdl = (sum(self._lens) / n) if n else 1.0
        self._idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    @property
    def passage_count(self) -> int:
        return len(self._passages)

    @classmethod
    def load(
        cls,
        site_dir: str | Path,
        base_url: str,
        *,
        clock: Callable[[], datetime] | None = None,
        max_chunks: int = MAX_DOC_CHUNKS,
        max_bytes: int = MAX_CORPUS_BYTES,
    ) -> DocsCorpus:
        site = Path(site_dir)
        if not site.is_dir():
            raise DocsCorpusError("docs_corpus_missing", "docs site directory does not exist")
        root = site.resolve()
        passages: list[DocsPassage] = []
        bytes_read = 0
        truncated = False
        candidates: list[tuple[str, Path]] = []
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            current = Path(dirpath)
            at_root = current == root
            dirnames[:] = sorted(
                d
                for d in dirnames
                if not (at_root and d in _SKIP_DIRS) and not (current / d).is_symlink()
            )
            for name in filenames:
                if not name.endswith(".html") or name in _SKIP_FILES:
                    continue
                path = current / name
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    rel = path.resolve().relative_to(root).as_posix()
                except (ValueError, OSError):
                    continue
                candidates.append((rel, path))
        candidates.sort(key=lambda item: item[0])
        for rel, path in candidates:
            if len(passages) >= max_chunks:
                truncated = True
                break
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if bytes_read + size > max_bytes:
                truncated = True
                break
            try:
                html = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            bytes_read += size
            page = _passages_from_html(html, rel, _page_url(base_url, rel))
            room = max_chunks - len(passages)
            if len(page) > room:
                page = page[:room]
                truncated = True
            passages.extend(page)
        if not passages:
            raise DocsCorpusError("docs_corpus_empty", "no readable docs page produced a passage")
        built_at = (clock or (lambda: datetime.now(UTC)))()
        return cls(passages, built_at=built_at, truncated=truncated, bytes_read=bytes_read)

    def search(self, term: str, limit: int) -> list[DocsPassage]:
        terms = sorted(set(tokenize(term)))
        if not terms or not self._passages:
            return []
        capped = max(1, min(MAX_SEARCH_LIMIT, int(limit)))
        scored: list[tuple[float, DocsPassage]] = []
        for passage, tf, dl in zip(self._passages, self._tfs, self._lens, strict=True):
            score = 0.0
            for t in terms:
                f = tf.get(t, 0)
                if not f:
                    continue
                norm = f + self._K1 * (1 - self._B + self._B * dl / self._avgdl)
                score += self._idf[t] * f * (self._K1 + 1) / norm
            if score > 0:
                scored.append((score, passage))
        scored.sort(key=lambda item: (-item[0], item[1].passage_id))
        return [replace(p, score=s) for s, p in scored[:capped]]
