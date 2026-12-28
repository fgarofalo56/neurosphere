"""Poller outcomes, settings, validators and wiring for ``export_folder``/``meter_categories``."""

from __future__ import annotations

import logging
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from neurosphere_connector_azure_billing import AzureBillingConnector, ExportNoClosedMonthError
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.clients import ClientLifetime
from neurosphere_core.cloud import Settings
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.sources_status import ConnectorRunStatus
from neurosphere_core.sources_status.summary import ConfiguredConnector, summarize
from neurosphere_workers.connector_config import VALIDATORS, stored
from neurosphere_workers.ingestion.billing_export import BillingExportSettings
from neurosphere_workers.runtime import RoleConfigError, backends_azure
from neurosphere_workers.runtime.factories import RuntimeConfig, build_billing_export
from neurosphere_workers.runtime.settings import AuthSettings, StoreSettings, WorkerSettings
from neurosphere_workers.sources_status.observe import observe_billing

from .support import NOW, PART0, FakeBlobSource, FakeIngest, make_poller, manifest

_DOMAIN = "commercial:synthco:neurosphere:domain:d1"


async def test_no_closed_month_is_not_a_failure_and_does_not_warn(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = FakeBlobSource(manifest(), {})
    source.error = ExportNoClosedMonthError()
    ingest = FakeIngest()
    poller = make_poller(source, ingest)
    with caplog.at_level(logging.INFO):
        await poller.tick()
    assert poller.last_status.status == "no_closed_month"
    assert ingest.events == []
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []

    seen = observe_billing(poller.last_status)
    assert (seen.state, seen.reason) == ("ok", "no_closed_month")
    run = ConnectorRunStatus(
        kind="billing_export",
        state=seen.state,
        reason=seen.reason,
        last_attempt_at=NOW,
        counts=seen.counts,
    )
    summary = summarize([run], [ConfiguredConnector("billing_export", True)])
    billing = next(s for s in summary.sources if s.source == "billing")
    assert (billing.state, billing.reason) == ("connected_no_data", "no_closed_month")


async def test_category_filter_posts_selected_rows_and_counts_the_rest() -> None:
    rows = (
        "Date,CostInBillingCurrency,BillingCurrencyCode,ResourceId,MeterId,meterCategory\n"
        "2026-10-02,1.00,USD,/r,m-ai,Cognitive Services\n"
        "2026-10-02,2.00,USD,/r,m-vm,Virtual Machines\n"
    )
    ingest = FakeIngest()
    poller = make_poller(FakeBlobSource(manifest((PART0,), rows=2), {PART0: rows.encode()}), ingest)
    poller._reader = AzureBillingConnector(  # pyright: ignore[reportPrivateUsage]
        source=FakeBlobSource(manifest((PART0,), rows=2), {PART0: rows.encode()}),
        basis="actual",
        amount_kind="invoiced",
        meter_categories=["Cognitive Services"],
    )
    await poller.tick()
    assert poller.last_status.status == "ok"
    assert [e["data"]["amount"] for e in ingest.events] == ["1.00"]
    assert observe_billing(poller.last_status).counts["rows_filtered_by_category"] == 1


async def test_missing_category_column_is_reported_as_such_and_posts_nothing() -> None:
    ingest = FakeIngest()
    rows = b"Date,CostInBillingCurrency,BillingCurrencyCode\n2026-10-02,1,USD\n"
    source = FakeBlobSource(manifest((PART0,), rows=1), {PART0: rows})
    poller = make_poller(source, ingest)
    poller._reader = AzureBillingConnector(  # pyright: ignore[reportPrivateUsage]
        source=source, basis="actual", amount_kind="invoiced", meter_categories=["x"]
    )
    await poller.tick()
    assert ingest.events == []
    seen = observe_billing(poller.last_status)
    assert (seen.state, seen.reason) == ("failed", "meter_category_column_missing")


def test_listing_too_large_has_its_own_reason() -> None:
    from neurosphere_workers.ingestion.billing_export import TickStatus

    seen = observe_billing(TickStatus(status="listing_too_large"))
    assert (seen.state, seen.reason) == ("failed", "export_folder_too_large")


def _body(**settings: Any) -> ConnectorConfig:
    base: dict[str, Any] = {
        "storage_account_url": "https://syntheticacct.blob.core.windows.net",
        "container": "exports",
        "api_base_url": "http://api.invalid",
        **settings,
    }
    return ConnectorConfig.model_validate(
        {
            "schema_version": "1.0.0",
            "connector_id": "billing-export-main",
            "connector_kind": "billing_export",
            "domain_ids": [_DOMAIN],
            "settings": base,
            "credential": {
                "kind": "key_vault_secret",
                "secret_uri": "https://ns-test.vault.azure.net/secrets/producer",
            },
            "enabled": True,
        }
    )


def _refused(config: ConnectorConfig) -> InvalidSchemaError:
    with pytest.raises(InvalidSchemaError) as caught:
        VALIDATORS["billing_export"](config, cloud="commercial")
    return caught.value


def test_stored_export_folder_is_accepted_and_normalised() -> None:
    config = _body(export_folder="/exports/daily/", meter_categories=" AI , Search ")
    VALIDATORS["billing_export"](config, cloud="commercial")
    built = stored.build_billing_export(config)
    assert built.export_folder == "exports/daily"
    assert built.meter_category_set == {"AI", "Search"}
    assert (
        stored.build_billing_export(_body(manifest_blob="a/manifest.json")).meter_category_set
        is None
    )


@pytest.mark.parametrize(
    ("settings", "reason", "pointer"),
    [
        ({}, "billing_export_manifest_blob_missing", "/settings/manifest_blob"),
        (
            {"manifest_blob": "a/manifest.json", "export_folder": "a/b"},
            "billing_export_location_conflict",
            "/settings/export_folder",
        ),
    ],
)
def test_neither_or_both_locations_are_refused(
    settings: dict[str, Any], reason: str, pointer: str
) -> None:
    error = _refused(_body(**settings))
    assert error.reason == reason
    assert error.errors is not None and error.errors[0].pointer == pointer


@pytest.mark.parametrize(
    "settings",
    [
        {"export_folder": "a/../b"},
        {"export_folder": "a//b"},
        {"export_folder": "/"},
        {"export_folder": "a\\b"},
        {"export_folder": "a/b", "meter_categories": " , "},
    ],
)
def test_bad_values_are_refused(settings: dict[str, Any]) -> None:
    assert _refused(_body(**settings)).reason == "connector_setting_invalid"


def test_folder_length_is_bounded() -> None:
    BillingExportSettings(export_folder="a" * 512)
    with pytest.raises(ValueError, match="export_folder"):
        BillingExportSettings(export_folder="a" * 513)


async def test_role_factory_refuses_both_locations(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "STORAGE_ACCOUNT_URL": "https://syntheticacct.blob.core.windows.net",
        "CONTAINER": "exports",
        "MANIFEST_BLOB": "r/manifest.json",
        "EXPORT_FOLDER": "exports/daily",
        "DOMAIN_ID": _DOMAIN,
        "PRODUCER_SECRET": "s-" + uuid.uuid4().hex,
    }.items():
        monkeypatch.setenv(f"NS_BILLING_EXPORT_{name}", value)
    monkeypatch.setenv("NS_API_BASE_URL", "http://api.invalid")
    config = RuntimeConfig(Settings(env="local"), WorkerSettings(), StoreSettings(), AuthSettings())
    async with ClientLifetime() as lifetime:
        with pytest.raises(RoleConfigError) as caught:
            await build_billing_export(config, lifetime)
    assert caught.value.reason == "billing_export_location_conflict"


def test_a_folder_alone_is_not_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_BILLING_EXPORT_EXPORT_FOLDER", "exports/daily")
    assert not BillingExportSettings().unconfigured


async def test_backend_passes_folder_and_categories_to_the_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    class _Source:
        def __init__(self, **kwargs: Any) -> None:
            seen.update(kwargs)

        async def close(self) -> None: ...

    class _Credential:
        def __init__(self, **_kwargs: Any) -> None: ...

        async def close(self) -> None: ...

    export = stored.build_billing_export(_body(export_folder="a/b", meter_categories="AI"))
    monkeypatch.setattr(backends_azure, "AzureBlobExportSource", _Source)
    monkeypatch.setattr(backends_azure, "DefaultAzureCredential", _Credential)
    monkeypatch.setattr(backends_azure, "_options", lambda *_a: {"export": export})
    async with ClientLifetime() as lifetime:
        ctx: Any = SimpleNamespace(lifetime=lifetime, settings=Settings(env="local"))
        reader: Any = backends_azure._billing_reader(ctx)  # pyright: ignore[reportPrivateUsage]
        assert (seen["export_folder"], seen["manifest_blob"]) == ("a/b", None)
        assert reader._meter_categories == {"ai"}
