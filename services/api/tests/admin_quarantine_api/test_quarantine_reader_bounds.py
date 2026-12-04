"""PRP-79 item 3: bounded scan, truncation and cursor stability of the quarantine reader."""

from __future__ import annotations

import asyncio

from neurosphere_api.admin.quarantine.reader import QuarantinePage, QuarantineReader
from quarantine_world import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FakeContainer,
    doc_id_for,
    make_record,
)


def _container(count: int) -> FakeContainer:
    container = FakeContainer()
    for n in range(count):
        container.put(make_record(n))
    return container


def _page(
    reader: QuarantineReader, *, limit: int = 100, cursor: str | None = None
) -> QuarantinePage:
    return asyncio.run(
        reader.page(customer_id=CUSTOMER, reason=None, date=None, limit=limit, cursor=cursor)
    )


def _ids(page: QuarantinePage) -> list[str]:
    return [record.doc_id for record, _ in page.records]


def test_scan_cap_sets_truncated_and_cursor_resumes() -> None:
    container = _container(10)
    reader = QuarantineReader(container, max_blobs=4)
    seen: list[str] = []
    cursor = None
    pages = 0
    while True:
        page = _page(reader, cursor=cursor)
        pages += 1
        seen.extend(_ids(page))
        assert len(page.records) <= 4
        if page.next_cursor is None:
            assert page.truncated is False
            break
        assert page.truncated is True
        cursor = page.next_cursor
    assert pages == 3
    assert sorted(seen) == sorted(doc_id_for(n) for n in range(10))
    assert len(seen) == len(set(seen))


def test_cap_counts_blobs_examined_not_returned() -> None:
    container = _container(6)
    reader = QuarantineReader(container, max_blobs=3)
    page = asyncio.run(
        reader.page(customer_id=CUSTOMER, reason=None, date="2030-01-01", limit=10, cursor=None)
    )
    assert page.records == [] and page.truncated is True and page.next_cursor is not None
    downloads = [c for c in container.calls if c.startswith("download")]
    assert downloads == []  # metadata pre-filter rejected all three, nothing was loaded


def test_exact_fit_is_not_truncated() -> None:
    reader = QuarantineReader(_container(4), max_blobs=4)
    page = _page(reader)
    assert len(page.records) == 4 and page.truncated is False and page.next_cursor is None


def test_limit_pages_with_cursor_and_no_overlap() -> None:
    reader = QuarantineReader(_container(5), max_blobs=100)
    first = _page(reader, limit=2)
    assert len(first.records) == 2 and first.next_cursor is not None and not first.truncated
    second = _page(reader, limit=2, cursor=first.next_cursor)
    third = _page(reader, limit=2, cursor=second.next_cursor)
    assert third.next_cursor is None
    everything = _ids(first) + _ids(second) + _ids(third)
    assert len(everything) == 5 and everything == sorted(everything)


def test_cursor_is_stable_under_inserts() -> None:
    container = _container(6)
    reader = QuarantineReader(container, max_blobs=100)
    first = _page(reader, limit=3)
    assert first.next_cursor == _ids(first)[-1]
    before = [d for d in _ids(first)]
    # Insert one blob sorting BEFORE the cursor and one AFTER it.
    cursor = first.next_cursor
    assert cursor is not None
    low = "0" * 64
    high = "f" * 64
    for doc in (low, high):
        record = make_record(1000).model_copy(update={"doc_id": doc})
        container.put(record)
    second = _page(reader, limit=100, cursor=cursor)
    after = _ids(second)
    assert low not in after and high in after
    assert not set(before) & set(after)
    assert len(after) == 4  # three remaining originals plus the high insert


def test_malformed_names_are_ignored() -> None:
    container = _container(2)
    container.put_raw("records/not-a-doc.json", b"{}")
    container.put_raw("records/" + "a" * 64 + ".txt", b"{}")
    container.put_raw("replayed/" + "b" * 64 + ".json", b"{}")
    reader = QuarantineReader(container, max_blobs=100)
    assert len(_page(reader).records) == 2
    assert not any("not-a-doc" in c for c in container.calls if c.startswith("download"))


def test_corrupt_record_is_skipped_not_fatal() -> None:
    container = _container(2)
    container.put_raw("records/" + "0" * 64 + ".json", b"not json", {})
    reader = QuarantineReader(container, max_blobs=100)
    assert len(_page(reader).records) == 2
