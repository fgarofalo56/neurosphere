"""PRP-109 item 4a (D1): every admin kind's body round-trips through the Cosmos row.

A body that validates on write must validate on read. The Cosmos store used to dump the body with
``exclude_none=True``, which dropped required-but-nullable fields (``kek_uri`` under
``local_development``, ``mcp_server.credential``), so the stored row failed validation (502
``admin_config_document_invalid``). The row now keeps explicit nulls.

Three twins: the in-memory repository, the Cosmos repository over a JSON-serialising fake
container (a real container stores JSON), and the compose emulator (``integration``; own
database, deleted afterwards).
"""

from __future__ import annotations

import base64
import copy
import json
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from azure.core import MatchConditions
from azure.cosmos.exceptions import CosmosResourceExistsError, CosmosResourceNotFoundError
from neurosphere_core.admin import (
    CosmosAdminConfigRepository,
    InMemoryAdminConfigRepository,
    create_admin_config_container,
)
from neurosphere_core.admin.cosmos_store import _from_row
from neurosphere_core.clients import ClientLifetime, create_cosmos_client
from neurosphere_core.cloud import Settings

EXAMPLES = (
    (Path(__file__).resolve().parents[4] / "packages" / "contracts" / "schemas" / "admin" / "v1")
    / "examples"
    / "valid"
)
CUSTOMER = "contoso"
ACTOR = "commercial:contoso:entra:person:p-" + "0c" * 32
MI = {
    "kind": "managed_identity",
    "managed_identity_client_id": "0b5d0c6e-1f2a-4b3c-8d4e-5f6a7b8c9d0e",
}
RESOURCE = (
    "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/rg-ns"
    "/providers/Microsoft.CognitiveServices/accounts/acct"
)
STORAGE = (
    "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/rg-ns"
    "/providers/Microsoft.Storage/storageAccounts/stnscontoso"
)
KEK = "https://kv-ns-contoso.vault.azure.net/keys/interaction-kek"
KIND_BY_STEM = {
    "producer-record": "producer",
    "connector-config": "connector_config",
    "domain-definition": "domain",
    "budget": "budget",
    "price-sheet-upload": "price_sheet",
    "review-policy-document": "review_policy",
    "system-setting": "system_setting",
}
# Declared by the contract but still refused by core (fail closed); see test_config_store.py.
PENDING_SETTING_KEYS = frozenset({"enforcement"})


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _example_bodies() -> list[Any]:
    out: list[Any] = []
    for path in sorted(EXAMPLES.glob("*.json")):
        stem = path.name.split(".")[0]
        if stem in KIND_BY_STEM:
            body = _json(path)
            if body.get("setting_key") in PENDING_SETTING_KEYS:
                continue
            cloud = "government" if "government" in path.name else "commercial"
            customer = "agency-a" if cloud == "government" else CUSTOMER
            out.append(pytest.param(KIND_BY_STEM[stem], body, cloud, customer, id=path.name))
        elif stem == "admin-config-document":
            envelope = _json(path)
            kind = envelope["kind"]
            if envelope["body"].get("setting_key") in PENDING_SETTING_KEYS:
                continue
            out.append(
                pytest.param(
                    kind, envelope["body"], "commercial", envelope["customer_id"], id=path.name
                )
            )
    return out


def _model_member(key: str, **over: Any) -> dict[str, Any]:
    member: dict[str, Any] = {
        "endpoint": "https://acct.openai.azure.com",
        "deployment": "gpt-4o",
        "api_version": "2024-10-21",
        "resource_id": RESOURCE,
        "credential": MI,
    }
    member.update(over)
    return {"schema_version": "1.0.0", "setting_key": key, "enabled": True, key: member}


def capture_body(provider: str = "key_vault_key", kek_uri: str | None = KEK) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "setting_key": "interaction_capture",
        "enabled": True,
        "interaction_capture": {
            "kek_provider": provider,
            "kek_uri": kek_uri,
            "content_storage_account_resource_id": STORAGE,
            "content_container": "interaction-content",
            "credential": MI,
        },
    }


def _setting_bodies() -> list[Any]:
    """One body per system-setting key core accepts, plus both capture KEK shapes."""
    bodies: dict[str, dict[str, Any]] = {
        "copilot": _model_member("copilot"),
        "judge": _model_member("judge"),
        "search": {
            "schema_version": "1.0.0",
            "setting_key": "search",
            "enabled": True,
            "search": {
                "endpoint": "https://ns-search.search.windows.net",
                "index_name": "neurosphere-catalog",
                "resource_id": None,
                "credential": MI,
            },
        },
        "scan": {
            "schema_version": "1.0.0",
            "setting_key": "scan",
            "enabled": True,
            "scan": {
                "interval_seconds": 3600,
                "scopes": ["/subscriptions/00000000-0000-0000-0000-000000000001"],
                "credential": MI,
            },
        },
        "mcp_server": {
            "schema_version": "1.0.0",
            "setting_key": "mcp_server",
            "enabled": True,
            "mcp_server": {
                "endpoint": "https://ns.example.com/mcp",
                "resource_id": None,
                "credential": None,
            },
        },
        "write_target": {
            "schema_version": "1.0.0",
            "setting_key": "write_target",
            "enabled": True,
            "write_target": {
                "target_kind": "foundry",
                "resource_id": RESOURCE,
                "credential": MI,
            },
        },
        "notifications": {
            "schema_version": "1.0.0",
            "setting_key": "notifications",
            "enabled": True,
            "notifications": {"egress_allowed_hosts": ["contoso.webhook.office.com"]},
        },
        "interaction_capture:key_vault_key": capture_body(),
        "interaction_capture:local_development": capture_body("local_development", None),
    }
    return [pytest.param(body, id=name) for name, body in bodies.items()]


class JsonContainer:
    """Cosmos-like container that stores JSON text, as the service does."""

    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], str] = {}
        self.n = 0

    def _stamp(self, body: dict[str, Any]) -> dict[str, Any]:
        self.n += 1
        row = json.loads(json.dumps(body)) | {"_etag": f'"cos-{self.n}"'}
        self.rows[(body["customer_id"], body["id"])] = json.dumps(row)
        return json.loads(self.rows[(body["customer_id"], body["id"])])

    async def read_item(self, item: str, partition_key: str) -> dict[str, Any]:
        raw = self.rows.get((partition_key, item))
        if raw is None:
            raise CosmosResourceNotFoundError(message="nf", response=None)
        return json.loads(raw)

    async def create_item(self, *, body: dict[str, Any]) -> dict[str, Any]:
        if (body["customer_id"], body["id"]) in self.rows:
            raise CosmosResourceExistsError(message="exists", response=None)
        return self._stamp(body)

    async def replace_item(
        self, *, item: str, body: dict[str, Any], etag: str, match_condition: MatchConditions
    ) -> dict[str, Any]:
        assert match_condition is MatchConditions.IfNotModified
        return self._stamp(body)

    def query_items(self, sql: str, *, parameters: list[dict[str, Any]], partition_key: str):  # type: ignore[no-untyped-def]
        values = {p["name"]: p["value"] for p in parameters}
        rows = [
            json.loads(raw)
            for (pk, _), raw in sorted(self.rows.items())
            if pk == partition_key and json.loads(raw)["kind"] == values["@kind"]
        ]

        async def gen():  # type: ignore[no-untyped-def]
            for r in rows:
                yield r

        return gen()


def _fake_store(cloud: str) -> CosmosAdminConfigRepository:
    return CosmosAdminConfigRepository(JsonContainer(), cloud=cloud)  # type: ignore[arg-type]


def _memory_store(cloud: str) -> InMemoryAdminConfigRepository:
    return InMemoryAdminConfigRepository(cloud=cloud)  # type: ignore[arg-type]


async def _assert_round_trip(store: Any, kind: str, body: dict[str, Any], customer: str) -> None:
    actor = ACTOR.replace("commercial:contoso", f"{store._cloud}:{customer}")
    created = await store.create(customer, kind, "rt-1", copy.deepcopy(body), updated_by=actor)
    assert await store.get(customer, kind, "rt-1") == created
    replaced = await store.replace(
        customer, kind, "rt-1", copy.deepcopy(body), if_match=created.etag.root, updated_by=actor
    )
    assert await store.get(customer, kind, "rt-1") == replaced
    assert [d.id.root for d in await store.list_by_kind(customer, kind)] == ["rt-1"]
    assert created.body.model_dump(mode="json") == replaced.body.model_dump(mode="json")


@pytest.mark.parametrize("make", [_memory_store, _fake_store], ids=["memory", "cosmos-fake"])
@pytest.mark.parametrize(("kind", "body", "cloud", "customer"), _example_bodies())
async def test_every_example_document_round_trips(
    make: Any, kind: str, body: dict[str, Any], cloud: str, customer: str
) -> None:
    await _assert_round_trip(make(cloud), kind, body, customer)


@pytest.mark.parametrize("make", [_memory_store, _fake_store], ids=["memory", "cosmos-fake"])
@pytest.mark.parametrize("body", _setting_bodies())
async def test_every_system_setting_body_round_trips(make: Any, body: dict[str, Any]) -> None:
    await _assert_round_trip(make("commercial"), "system_setting", body, CUSTOMER)


async def test_capture_kek_uri_null_is_stored_explicitly_and_read_back_null() -> None:
    store = _fake_store("commercial")
    await store.create(
        CUSTOMER,
        "system_setting",
        "interaction_capture",
        capture_body("local_development", None),
        updated_by=ACTOR,
    )
    raw = json.loads(store._container.rows[(CUSTOMER, "system_setting:interaction_capture")])  # type: ignore[attr-defined]
    capture = raw["document"]["body"]["interaction_capture"]
    assert "kek_uri" in capture and capture["kek_uri"] is None
    got = await store.get(CUSTOMER, "system_setting", "interaction_capture")
    assert got is not None
    assert got.body.interaction_capture.kek_uri is None  # type: ignore[union-attr]


async def test_rows_written_before_the_fix_without_optional_defaults_still_read() -> None:
    """Old rows lack null optionals; a field with a default parses, validation is not weakened."""
    store = _fake_store("commercial")
    created = await store.create(
        CUSTOMER,
        "system_setting",
        "interaction_capture",
        capture_body(),
        updated_by=ACTOR,
    )
    key = (CUSTOMER, "system_setting:interaction_capture")
    row = json.loads(store._container.rows[key])  # type: ignore[attr-defined]

    def strip_nulls(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: strip_nulls(v) for k, v in value.items() if v is not None}
        if isinstance(value, list):
            return [strip_nulls(v) for v in value]
        return value

    old = strip_nulls(row)
    assert _from_row(old, CUSTOMER).body == created.body

    # A capture row missing the required-nullable kek_uri stays invalid (not silently tolerated).
    broken = copy.deepcopy(row)
    del broken["document"]["body"]["interaction_capture"]["kek_uri"]
    from neurosphere_core.errors import DependencyTransientError

    with pytest.raises(DependencyTransientError):
        _from_row(broken, CUSTOMER)


# ------------------------------------------------------------------ emulator (integration)


@pytest.fixture
async def emulator_store(
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[CosmosAdminConfigRepository]:
    monkeypatch.setenv("NS_COSMOS_KEY", base64.b64encode(b"emulator-ignores-this").decode())
    settings = Settings(env="local")
    name = f"ns_admin_config_rt_{uuid.uuid4().hex[:8]}"
    async with ClientLifetime() as lifetime:
        client = create_cosmos_client(settings, lifetime=lifetime)
        try:
            db = await client.create_database_if_not_exists(id=name)
            await create_admin_config_container(db)
            yield CosmosAdminConfigRepository.from_client(client, database=name, cloud="commercial")
        finally:
            await client.delete_database(name)


@pytest.mark.integration
async def test_system_setting_bodies_round_trip_on_the_emulator(
    emulator_store: CosmosAdminConfigRepository,
) -> None:
    for index, param in enumerate(_setting_bodies()):
        body = param.values[0]
        created = await emulator_store.create(
            CUSTOMER, "system_setting", f"rt-{index}", copy.deepcopy(body), updated_by=ACTOR
        )
        assert await emulator_store.get(CUSTOMER, "system_setting", f"rt-{index}") == created
    listed = await emulator_store.list_by_kind(CUSTOMER, "system_setting")
    assert len(listed) == len(_setting_bodies())


@pytest.mark.integration
@pytest.mark.parametrize(("kind", "body", "cloud", "customer"), _example_bodies())
async def test_example_documents_round_trip_on_the_emulator(
    emulator_store: CosmosAdminConfigRepository,
    kind: str,
    body: dict[str, Any],
    cloud: str,
    customer: str,
) -> None:
    if cloud != "commercial":
        pytest.skip("emulator store is bound to the commercial cloud")
    await _assert_round_trip(emulator_store, kind, body, customer)
