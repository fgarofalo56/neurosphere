"""PRP-87 item 6: moved Cosmos classes keep their old import path through a PEP 562 shim."""

from __future__ import annotations

import ast
import importlib
import importlib.util
import pathlib

import pytest

# (old module, new module, moved names)
_SPLITS = [
    (
        "neurosphere_core.auth.scope.policy_admin",
        "neurosphere_core.auth.scope.policy_admin_cosmos",
        ["CosmosPolicyAdminRepository"],
    ),
    (
        "neurosphere_core.gateway.records",
        "neurosphere_core.gateway.records_cosmos",
        ["CosmosGatewayRecordStore"],
    ),
    (
        "neurosphere_core.lifecycle.jobs",
        "neurosphere_core.lifecycle.jobs_cosmos",
        ["CosmosJobStore"],
    ),
    (
        "neurosphere_api.sandbox.repository",
        "neurosphere_api.sandbox.repository_cosmos",
        ["CosmosSandboxStore"],
    ),
    (
        "neurosphere_api.ingest.publisher",
        "neurosphere_api.ingest.publisher_eventhubs",
        ["EventHubsPublisher"],
    ),
]
_IDS = [split[0].rsplit(".", 1)[1] for split in _SPLITS]


@pytest.mark.parametrize("split", _SPLITS, ids=_IDS)
def test_old_path_serves_the_moved_class(split: tuple[str, str, list[str]]) -> None:
    old_mod = importlib.import_module(split[0])
    new_mod = importlib.import_module(split[1])
    for name in split[2]:
        assert getattr(old_mod, name) is getattr(new_mod, name)
        assert getattr(new_mod, name).__module__ == split[1]


@pytest.mark.parametrize("split", _SPLITS, ids=_IDS)
def test_unknown_names_still_raise_attribute_error(split: tuple[str, str, list[str]]) -> None:
    with pytest.raises(AttributeError):
        getattr(importlib.import_module(split[0]), "NoSuchName")  # noqa: B009


@pytest.mark.parametrize("split", _SPLITS[:4], ids=_IDS[:4])
def test_all_still_lists_the_moved_names(split: tuple[str, str, list[str]]) -> None:
    exported = importlib.import_module(split[0]).__all__
    for name in split[2]:
        assert name in exported


def test_publisher_is_the_neutral_event_publisher_port() -> None:
    from neurosphere_api.ingest.publisher import InMemoryPublisher, Publisher
    from neurosphere_core.platform.ports.events import EventPublisher

    assert Publisher is EventPublisher
    assert isinstance(InMemoryPublisher(), EventPublisher)


@pytest.mark.parametrize("split", _SPLITS, ids=_IDS)
def test_twin_does_not_import_its_old_module(split: tuple[str, str, list[str]]) -> None:
    """A twin importing its old module closes an import cycle (CodeQL py/unsafe-cyclic-import)."""
    spec = importlib.util.find_spec(split[1])
    assert spec is not None
    assert spec.origin is not None
    tree = ast.parse(pathlib.Path(spec.origin).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.module != split[0], f"{split[1]} imports {split[0]}"
        elif isinstance(node, ast.Import):
            assert split[0] not in [alias.name for alias in node.names]
