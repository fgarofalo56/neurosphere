"""Export-folder manifest selection and the meter category filter. Synthetic data only."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from neurosphere_connector_azure_billing import (
    AzureBillingConnector,
    AzureBlobExportSource,
    ExportNoClosedMonthError,
    blob_source,
)
from neurosphere_connector_azure_billing.blob_source import select_manifest
from neurosphere_core.errors import ForbiddenError, InvalidSchemaError

FOLDER = "exports/daily"
NOW = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
HEADER = "Date,CostInBillingCurrency,BillingCurrencyCode,ResourceId,MeterId,meterCategory\n"


def _at(day: int, month: int = 11, year: int = 2026) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)


def _run(period: str, run: str) -> str:
    return f"{FOLDER}/{period}/{run}/manifest.json"


OCT_1 = _run("20261001-20261031", "run-a")
OCT_2 = _run("20261001-20261031", "run-b")
SEP = _run("20260901-20260930", "run-s")
NOV = _run("20261101-20261130", "run-n")


def _select(blobs: list[tuple[str, datetime]], now: datetime = NOW) -> str | None:
    return select_manifest(blobs, folder=FOLDER, now=now)


def test_newest_closed_month_wins_and_within_it_the_latest_written_run() -> None:
    blobs = [
        (SEP, _at(30)),  # written last of all, but an older month
        (OCT_2, _at(8)),
        (OCT_1, _at(6)),
        (NOV, _at(18)),  # open month
    ]
    assert _select(blobs) == OCT_2
    assert _select([(OCT_1, _at(9)), (OCT_2, _at(8))]) == OCT_1


def test_a_file_written_before_the_month_settled_is_never_used() -> None:
    early = datetime(2026, 11, 5, 23, 59, 59, tzinfo=UTC)
    assert _select([(OCT_1, early)]) is None
    assert _select([(OCT_1, early), (SEP, _at(6, 10))]) == SEP
    assert _select([(OCT_1, early), (OCT_2, _at(6))]) == OCT_2


def test_a_run_over_part_of_a_month_is_never_used() -> None:
    start_only = _run("20261001-20261003", "run-p")
    end_only = _run("20261002-20261031", "run-q")
    assert _select([(OCT_1, _at(6)), (start_only, _at(8)), (end_only, _at(9))]) == OCT_1
    assert _select([(start_only, _at(8)), (end_only, _at(9))]) is None


def test_february_ends_on_its_own_last_day() -> None:
    now = datetime(2028, 3, 10, tzinfo=UTC)
    written = datetime(2028, 3, 7, tzinfo=UTC)
    leap = _run("20280201-20280229", "r")
    assert _select([(_run("20280201-20280228", "r"), written)], now) is None
    assert _select([(leap, written)], now) == leap


def test_an_open_month_alone_selects_nothing() -> None:
    assert _select([(NOV, _at(18))]) is None
    assert _select([]) is None


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2026, 11, 1, 0, 0, tzinfo=UTC), SEP),
        (datetime(2026, 11, 5, 23, 59, 59, tzinfo=UTC), SEP),
        (datetime(2026, 11, 6, 0, 0, tzinfo=UTC), OCT_1),
    ],
)
def test_a_month_is_closed_only_after_five_full_days(now: datetime, expected: str) -> None:
    blobs = [(SEP, _at(6, 10)), (OCT_1, _at(6))]
    assert blob_source.MONTH_SETTLE_DAYS == 5
    assert _select(blobs, now) == expected


def test_year_boundary() -> None:
    december = _run("20261201-20261231", "r")
    january = _run("20270101-20270131", "r")
    blobs = [(december, _at(6, 1, 2027)), (january, _at(6, 2, 2027))]
    assert _select(blobs, datetime(2027, 1, 5, tzinfo=UTC)) is None
    assert _select(blobs, datetime(2027, 1, 6, tzinfo=UTC)) == december
    assert _select(blobs, datetime(2027, 2, 6, tzinfo=UTC)) == january


def test_blobs_outside_the_documented_layout_are_ignored() -> None:
    junk = [
        f"{FOLDER}/manifest.json",
        f"{FOLDER}/20261001-20261031/manifest.json",
        f"{FOLDER}/20261001-20261031/run/nested/manifest.json",
        f"{FOLDER}/20261001-20261031/run/part0.csv",
        f"{FOLDER}/20261001-20261031/run/manifest.json.bak",
        f"{FOLDER}/20261001-20261131/run/manifest.json",  # not a date
        f"{FOLDER}/20260901-20261031/run/manifest.json",  # two months
        f"{FOLDER}/20261031-20261001/run/manifest.json",  # reversed
        f"{FOLDER}-other/20261001-20261031/run/manifest.json",
    ]
    assert _select([(name, _at(10)) for name in junk]) is None
    assert _select([*((n, _at(12)) for n in junk), (SEP, _at(1))]) == SEP


@dataclass
class _Blob:
    name: str
    last_modified: datetime


class _Stream:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def readall(self) -> bytes:
        return self._data


class _NotFoundError(Exception):
    status_code = 404


class FakeContainer:
    """The three ``ContainerClient`` calls the source uses."""

    def __init__(self) -> None:
        self.blobs: dict[str, tuple[bytes, datetime]] = {}
        self.prefixes: list[str] = []
        self.list_error: Exception | None = None

    def add(self, name: str, data: bytes, modified: datetime) -> None:
        self.blobs[name] = (data, modified)

    def add_run(self, manifest_name: str, rows: str, modified: datetime, count: int) -> None:
        part = manifest_name.replace("manifest.json", "part0.csv")
        doc = {"blobCount": 1, "dataRowCount": count, "blobs": [{"blobName": part}]}
        self.add(manifest_name, json.dumps(doc).encode(), modified)
        self.add(part, (HEADER + rows).encode(), modified)

    async def list_blobs(self, *, name_starts_with: str) -> AsyncIterator[_Blob]:
        self.prefixes.append(name_starts_with)
        if self.list_error is not None:
            raise self.list_error
        for name in sorted(self.blobs):
            if name.startswith(name_starts_with):
                yield _Blob(name, self.blobs[name][1])

    def get_blob_client(self, name: str) -> Any:
        container = self

        class _Client:
            async def download_blob(self) -> _Stream:
                if name not in container.blobs:
                    raise _NotFoundError(name)
                return _Stream(container.blobs[name][0])

        return _Client()


def _source(
    monkeypatch: pytest.MonkeyPatch, container: FakeContainer, **kwargs: Any
) -> AzureBlobExportSource:
    monkeypatch.setattr(
        "azure.storage.blob.aio.ContainerClient", lambda *_a, **_k: container, raising=True
    )
    kwargs.setdefault("clock", lambda: NOW)
    return AzureBlobExportSource(
        account_url="https://syntheticacct.blob.core.windows.net",
        container="exports",
        credential=None,
        **kwargs,
    )


def test_exactly_one_location_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    for kwargs in ({}, {"manifest_blob": "a/manifest.json", "export_folder": FOLDER}):
        with pytest.raises(ValueError, match="exactly one"):
            _source(monkeypatch, FakeContainer(), **kwargs)


async def test_folder_mode_reads_the_chosen_run_and_resolves_once_per_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    container = FakeContainer()
    container.add_run(OCT_1, "2026-10-02,1,USD,/r,m,AI\n", _at(12), 1)
    connector = AzureBillingConnector(
        source=_source(monkeypatch, container, export_folder=FOLDER), basis="actual"
    )
    first = await connector.read()
    assert [a.cost for a in first.aggregates] == [Decimal(1)]
    assert container.prefixes == [f"{FOLDER}/"]
    assert first.export.complete

    container.add_run(OCT_2, "2026-10-02,2,USD,/r,m,AI\n", _at(14), 1)
    second = await connector.read()
    assert [a.cost for a in second.aggregates] == [Decimal(2)]
    assert len(container.prefixes) == 2


async def test_folder_without_a_closed_month_is_its_own_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    container = FakeContainer()
    container.add_run(NOV, "2026-11-02,1,USD,/r,m,AI\n", _at(3), 1)
    source = _source(monkeypatch, container, export_folder=FOLDER)
    with pytest.raises(ExportNoClosedMonthError):
        await source.read_manifest()


async def test_listing_is_bounded_and_errors_are_mapped(monkeypatch: pytest.MonkeyPatch) -> None:
    container = FakeContainer()
    container.add_run(OCT_1, "2026-10-02,1,USD,/r,m,AI\n", _at(12), 1)
    source = _source(monkeypatch, container, export_folder=FOLDER)
    monkeypatch.setattr(blob_source, "MAX_LISTED_BLOBS", 1)
    with pytest.raises(InvalidSchemaError) as caught:
        await source.read_manifest()
    assert caught.value.reason == "export_folder_listing_too_large"

    class _DeniedError(Exception):
        status_code = 403

    container.list_error = _DeniedError()
    with pytest.raises(ForbiddenError):
        await source.read_manifest()


async def test_manifest_blob_mode_does_not_list(monkeypatch: pytest.MonkeyPatch) -> None:
    container = FakeContainer()
    container.add_run(NOV, "2026-11-02,1,USD,/r,m,AI\n", _at(3), 1)
    source = _source(monkeypatch, container, manifest_blob=NOV)
    assert await source.read_manifest() == container.blobs[NOV][0]
    assert container.prefixes == []


CATEGORY_ROWS = (
    "2026-10-02,1.00,USD,/r,m-ai,Cognitive Services\n"
    "2026-10-02,2.00,USD,/r,m-vm,Virtual Machines\n"
    "2026-10-03,3.00,USD,/r,m-ai,COGNITIVE SERVICES\n"
    "2026-10-03,4.00,USD,/r,m-x,Cognitive Services Extra\n"
    "2026-10-03,5.00,USD,/r,m-none,\n"
)


async def test_category_filter_is_exact_and_completeness_counts_every_row(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    container = FakeContainer()
    container.add_run(OCT_1, CATEGORY_ROWS, _at(12), 5)
    result = await AzureBillingConnector(
        source=_source(monkeypatch, container, export_folder=FOLDER),
        basis="actual",
        meter_categories=["cognitive services"],
    ).read()
    assert sorted(a.cost for a in result.aggregates if a.cost is not None) == [1, 3]
    assert result.rows_filtered_by_category == 3
    assert result.export.rows_read == 5
    assert result.export.complete

    unfiltered = await AzureBillingConnector(
        source=_source(monkeypatch, container, export_folder=FOLDER), basis="actual"
    ).read()
    assert len(unfiltered.aggregates) == 5
    assert unfiltered.rows_filtered_by_category == 0


async def test_category_filter_without_the_column_fails_and_returns_no_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    container = FakeContainer()
    container.add_run(OCT_1, CATEGORY_ROWS, _at(12), 5)
    part = OCT_1.replace("manifest.json", "part0.csv")
    container.add(
        part,
        b"Date,CostInBillingCurrency,BillingCurrencyCode,ResourceId,MeterId\n"
        b"2026-10-02,1,USD,/r,m\n",
        _at(2),
    )
    source = _source(monkeypatch, container, export_folder=FOLDER)
    with pytest.raises(InvalidSchemaError) as caught:
        await AzureBillingConnector(source=source, basis="actual", meter_categories=["x"]).read()
    assert caught.value.reason == "export_meter_category_column_missing"
    assert (await AzureBillingConnector(source=source, basis="actual").read()).aggregates
