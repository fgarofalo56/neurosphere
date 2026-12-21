"""PRP-88 AC 7: the public names the API and the existing tests import stay where they were."""

from __future__ import annotations

import importlib
import inspect

import pytest
from neurosphere_workers.runtime import factories

WIRING_NAMES = (
    "LedgerSettings",
    "build_pipeline_deps",
    "ensure_blob_container",
    "ensure_cosmos_containers",
    "load_price_table",
)
OTHER_NAMES = (
    ("neurosphere_workers.ingestion.consumer", "IngestionConsumer"),
    ("neurosphere_workers.ingestion.consumer", "to_raw_message"),
    ("neurosphere_workers.archive.factory", "create_archive_sink"),
    ("neurosphere_workers.quarantine", "create_quarantine_container"),
    ("neurosphere_workers.quarantine.blob", "create_quarantine_container"),
    ("neurosphere_workers.admin_platform.prices", "list_stored_snapshots"),
    ("neurosphere_workers.admin_platform.prices", "ledger_price_table"),
)


@pytest.mark.parametrize("name", factories.__all__)
def test_every_factories_public_name_imports(name: str) -> None:
    assert hasattr(factories, name)


@pytest.mark.parametrize("name", WIRING_NAMES)
def test_wiring_public_names_import(name: str) -> None:
    module = importlib.import_module("neurosphere_workers.ingestion.wiring")
    assert hasattr(module, name)


@pytest.mark.parametrize(("module", "name"), OTHER_NAMES)
def test_other_public_names_import(module: str, name: str) -> None:
    assert hasattr(importlib.import_module(module), name)


def test_build_pipeline_deps_keeps_its_signature() -> None:
    from neurosphere_workers.ingestion.wiring import build_pipeline_deps

    parameters = inspect.signature(build_pipeline_deps).parameters
    assert list(parameters) == [
        "settings",
        "lifetime",
        "ingestion",
        "ledger",
        "archive",
        "quarantine",
        "price_table",
    ]
    assert all(
        parameters[name].kind is inspect.Parameter.KEYWORD_ONLY for name in list(parameters)[1:]
    )


def test_the_builders_mapping_and_runtime_config_keep_their_shape() -> None:
    assert len(factories.BUILDERS) == 19  # PRP-130 added attestation
    fields = [field for field in factories.RuntimeConfig.__dataclass_fields__]
    assert fields == ["settings", "worker", "store", "auth"]
