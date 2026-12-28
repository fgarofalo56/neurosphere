"""PRP-126 item 2: approved list, catalog alias lookup and the known-application loader."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from neurosphere_core.catalog.protocol import AliasKey
from neurosphere_core.detections.shadow_ai import (
    KnownAiApps,
    KnownAppsError,
    RepositoryAliasLookup,
    SanctionedResolver,
    ShadowAiSettings,
    parse_approved,
    parse_report_id,
    report_id,
)
from neurosphere_core.detections.shadow_ai.codec import app_id_of

_NS = uuid.UUID(int=12602)


def guid(name: str) -> str:
    return str(uuid.uuid5(_NS, name))


A, B, C = guid("a"), guid("b"), guid("c")


class Aliases:
    def __init__(
        self, values: dict[tuple[str, str], str], *, fail: bool = False, status: str = "active"
    ) -> None:
        self.status = status
        self.values = values
        self.fail = fail
        self.keys: list[AliasKey] = []
        self.scopes: list[Any] = []

    async def resolve_alias(self, scope: Any, key: AliasKey) -> str | None:
        if self.fail:
            raise RuntimeError("down")
        self.keys.append(key)
        self.scopes.append(scope)
        return self.values.get((key.alias_kind, key.alias_value))

    async def get_entity(self, scope: Any, entity_id: str) -> Any:
        return SimpleNamespace(lifecycle_status=self.status)


async def _scope() -> str:
    return "worker-scope"


def test_approved_list_parsing() -> None:
    assert parse_approved(None) == frozenset()
    assert parse_approved(f" {A.upper()} , {B}") == {A, B}
    with pytest.raises(ValueError):
        parse_approved("chatgpt")
    with pytest.raises(ValueError):
        parse_approved(",".join(guid(str(n)) for n in range(201)))


def test_settings_read_the_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NS_WORKER_DETECT_SHADOW_AI_ENABLED", "true")
    monkeypatch.setenv("NS_WORKER_DETECT_SHADOW_AI_APPROVED_APPS", A)
    settings = ShadowAiSettings()
    assert settings.enabled is True
    assert settings.approved_app_ids() == {A}
    assert settings.alias_source_ids() == ("entra",)
    assert settings.window_days == 30


async def test_approved_ids_are_sanctioned_without_asking_the_catalog() -> None:
    aliases = Aliases({})
    resolver = SanctionedResolver([A], RepositoryAliasLookup(aliases, _scope))
    read = await resolver.resolve([A])
    assert read.sanctioned == {A}
    assert read.catalog_checked is True
    assert aliases.keys == []


async def test_a_catalog_alias_external_or_native_id_is_sanctioned() -> None:
    aliases = Aliases({("external_id", B): "x", ("source_native_id", C): "y"})
    resolver = SanctionedResolver([], RepositoryAliasLookup(aliases, _scope))
    read = await resolver.resolve([A, B, C])
    assert read.sanctioned == {B, C}
    assert {k.alias_source_id for k in aliases.keys} == {"entra"}
    assert set(aliases.scopes) == {"worker-scope"}  # the worker's own scope, never a bypass


async def test_a_failed_catalog_read_sanctions_nothing() -> None:
    resolver = SanctionedResolver([A], RepositoryAliasLookup(Aliases({}, fail=True), _scope))
    read = await resolver.resolve([A, B])
    assert read.sanctioned == {A}
    assert read.catalog_checked is False
    assert read.reason == "catalog_read_failed"


async def test_no_catalog_configured_is_reported() -> None:
    read = await SanctionedResolver([]).resolve([A])
    assert read.sanctioned == frozenset()
    assert read.catalog_checked is False


def test_report_id_round_trip_and_feature() -> None:
    from datetime import date

    rid = report_id("app-a.x", date(2026, 12, 18))
    assert rid == "esa-app-a.x-20261218"
    assert parse_report_id(rid) == ("app-a.x", date(2026, 12, 18))
    assert parse_report_id("m365-usage-d28-20261218") is None
    assert parse_report_id("esa-app-2026") is None
    assert app_id_of(f"app-{A}") == A
    assert app_id_of("app-nope") is None
    with pytest.raises(ValueError):
        report_id("Bad_Key", date(2026, 12, 18))


_LIST = """version: 2026-12-19
apps:
  - key: app-a
    name: App A
    category: generative-ai-assistant
    app_id: {app_id}
    source_url: https://learn.microsoft.com/a
    retrieved: 2026-12-19
"""


def test_known_list_loader() -> None:
    loaded = KnownAiApps.from_yaml(_LIST.format(app_id=A))
    assert loaded.version == "2026-12-19"
    assert loaded.by_app_id()[A].key == "app-a"
    for broken in (
        _LIST.format(app_id=A).replace("    retrieved: 2026-12-19\n", ""),
        _LIST.format(app_id=A).replace("    source_url: https://learn.microsoft.com/a\n", ""),
        _LIST.format(app_id=A).replace("version: 2026-12-19", "version: soon"),
        "not: [valid",
        "- a list",
    ):
        with pytest.raises(KnownAppsError):
            KnownAiApps.from_yaml(broken)


@pytest.mark.parametrize("status", ["draft", "deprecated", "retired"])
async def test_only_an_active_catalog_entity_sanctions(status: str) -> None:
    aliases = Aliases({("external_id", B): "x"}, status=status)
    read = await SanctionedResolver([], RepositoryAliasLookup(aliases, _scope)).resolve([B])
    assert read.sanctioned == frozenset()
    assert read.catalog_checked is True
