"""Shared ``AdminConfigRepository`` checks (PRP-89 item 4): in-memory twin, PostgreSQL, Cosmos.

Every check takes ``make(cloud=..., clock=...)``, the constructor options all implementations
have, and uses customers of its own, so several checks may share a database. All stores that one
check makes read the same storage, except on the in-memory twin: make one store per check.
"""

from __future__ import annotations

import asyncio
import traceback
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import Response
from neurosphere_api.admin.platform.deps import set_etag as set_platform_etag
from neurosphere_api.admin.system.deps import set_etag as set_system_etag
from neurosphere_core.admin.store import AdminConfigRepository, AdminConfigStoreBase
from neurosphere_core.errors import InvalidSchemaError, NotFoundError, StaleVersionError

Make = Callable[..., AdminConfigStoreBase]
Check = Callable[[Make], Awaitable[None]]


class StepClock:
    """Each call is one second later."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


def failing_code(caught: pytest.ExceptionInfo[BaseException]) -> tuple[str, str]:
    """Where a check failed: the function, and the failing line of this file with the next one."""
    frames = [f for f in traceback.extract_tb(caught.tb) if Path(f.filename) == Path(__file__)]
    assert frames
    line = frames[-1].lineno
    assert line is not None
    source = Path(__file__).read_text(encoding="utf-8").splitlines()
    return frames[-1].name, " ".join(text.strip() for text in source[line - 1 : line + 1])


def new_customer() -> str:
    return f"cust-{uuid.uuid4().hex[:12]}"


def actor(customer: str, mark: str = "0c") -> str:
    return f"commercial:{customer}:entra:person:p-" + mark * 32


def domain_body(customer: str, name: str = "Finance", **fields: Any) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "domain_id": f"commercial:{customer}:neurosphere:domain:finance",
        "display_name": name,
        "classification": "confidential",
        "residency_region": "eastus2",
        "status": "active",
        "is_control_domain": False,
        **fields,
    }


def setting_body() -> dict[str, Any]:
    """``resource_id`` and ``credential`` are required and nullable."""
    return {
        "schema_version": "1.0.0",
        "setting_key": "mcp_server",
        "enabled": True,
        "mcp_server": {
            "endpoint": "https://ns.example.com/mcp",
            "resource_id": None,
            "credential": None,
        },
    }


def _ids(documents: list[Any]) -> list[str]:
    return [d.id.root for d in documents]


async def check_lifecycle(make: Make) -> None:
    store = make(cloud="commercial", clock=StepClock())
    assert isinstance(store, AdminConfigRepository)
    customer = new_customer()
    by, other = actor(customer), actor(customer, "1d")
    created = await store.create(customer, "domain", "fin", domain_body(customer), updated_by=by)
    assert (created.version.root, created.status) == (1, "active")
    assert created.updated_at.root == "2026-12-12T09:00:01.000000Z"
    assert await store.get(customer, "domain", "fin") == created

    second = await store.replace(
        customer,
        "domain",
        "fin",
        domain_body(customer, "Größe 監査"),
        if_match=created.etag.root,
        updated_by=other,
    )
    assert (second.version.root, second.status) == (2, "active")
    assert (second.updated_by.root, second.updated_at.root > created.updated_at.root) == (
        other,
        True,
    )
    assert second.body.model_dump(mode="json")["display_name"] == "Größe 監査"
    assert await store.get(customer, "domain", "fin") == second

    retired = await store.retire(
        customer, "domain", "fin", if_match=second.etag.root, updated_by=by
    )
    assert (retired.version.root, retired.status, retired.body) == (3, "retired", second.body)
    assert await store.get(customer, "domain", "fin") == retired
    assert len({created.etag.root, second.etag.root, retired.etag.root}) == 3


async def check_retired_is_final(make: Make) -> None:
    store, customer = make(cloud="commercial"), new_customer()
    by, body = actor(customer), domain_body(customer)
    created = await store.create(customer, "domain", "fin", body, updated_by=by)
    retired = await store.retire(
        customer, "domain", "fin", if_match=created.etag.root, updated_by=by
    )
    etag = retired.etag.root
    with pytest.raises(StaleVersionError) as caught:
        await store.replace(customer, "domain", "fin", body, if_match=etag, updated_by=by)
    assert caught.value.reason == "admin_config_retired"
    with pytest.raises(StaleVersionError) as caught:
        await store.retire(customer, "domain", "fin", if_match=etag, updated_by=by)
    assert caught.value.reason == "admin_config_retired"
    with pytest.raises(StaleVersionError) as caught:
        await store.create(customer, "domain", "fin", body, updated_by=by)
    assert caught.value.reason == "admin_config_exists"
    assert await store.get(customer, "domain", "fin") == retired


async def check_create_only(make: Make) -> None:
    store, customer = make(cloud="commercial"), new_customer()

    async def create(number: int) -> str | None:
        body = domain_body(customer, f"Writer {number}")
        try:
            made = await store.create(customer, "domain", "fin", body, updated_by=actor(customer))
        except StaleVersionError as exc:
            assert exc.reason == "admin_config_exists"
            return None
        return made.etag.root

    etags = [e for e in await asyncio.gather(*(create(n) for n in range(8))) if e is not None]
    assert len(etags) == 1
    stored = await store.get(customer, "domain", "fin")
    assert stored is not None
    assert stored.etag.root == etags[0]


async def check_stale_etag(make: Make) -> None:
    store, customer = make(cloud="commercial"), new_customer()
    by, body = actor(customer), domain_body(customer)
    first = await store.create(customer, "domain", "fin", body, updated_by=by)
    second = await store.replace(
        customer, "domain", "fin", body, if_match=first.etag.root, updated_by=by
    )
    for etag in (first.etag.root, "unknown", ""):
        with pytest.raises(StaleVersionError) as caught:
            await store.replace(customer, "domain", "fin", body, if_match=etag, updated_by=by)
        assert caught.value.reason == "admin_config_modified"
        with pytest.raises(StaleVersionError) as caught:
            await store.retire(customer, "domain", "fin", if_match=etag, updated_by=by)
        assert caught.value.reason == "admin_config_modified"
    assert await store.get(customer, "domain", "fin") == second


async def check_etag_survives_the_http_headers(make: Make) -> None:
    """The admin routes send the etag through ``set_etag`` and use ``If-Match`` as it comes."""
    store, customer = make(cloud="commercial"), new_customer()
    by, body = actor(customer), domain_body(customer)
    current = await store.create(customer, "domain", "fin", body, updated_by=by)
    for set_etag in (set_platform_etag, set_system_etag):
        response = Response()
        set_etag(response, current.etag.root)
        current = await store.replace(
            customer, "domain", "fin", body, if_match=response.headers["ETag"], updated_by=by
        )
    read = await store.get(customer, "domain", "fin")
    assert read == current
    response = Response()
    set_platform_etag(response, current.etag.root)
    retired = await store.retire(
        customer, "domain", "fin", if_match=response.headers["ETag"], updated_by=by
    )
    assert (retired.version.root, retired.status) == (4, "retired")


async def check_storage_decides_the_etag(make: Make) -> None:
    """The primitive under ``replace``: a writer that passed the first read can still lose."""
    store, customer = make(cloud="commercial"), new_customer()
    by, body = actor(customer), domain_body(customer)
    first = await store.create(customer, "domain", "fin", body, updated_by=by)
    second = await store.replace(
        customer, "domain", "fin", body, if_match=first.etag.root, updated_by=by
    )
    with pytest.raises(StaleVersionError) as caught:
        await store._replace(first, if_match=first.etag.root)
    assert caught.value.reason == "admin_config_modified"
    assert await store.get(customer, "domain", "fin") == second

    absent = first.model_copy(update={"id": type(first.id)("gone")})
    with pytest.raises(StaleVersionError) as caught:
        await store._replace(absent, if_match=first.etag.root)
    assert caught.value.reason == "admin_config_modified"
    assert await store.get(customer, "domain", "gone") is None


async def check_one_winner_per_etag(make: Make) -> None:
    store, customer = make(cloud="commercial"), new_customer()
    by = actor(customer)
    first = await store.create(customer, "domain", "fin", domain_body(customer), updated_by=by)

    async def replace(number: int) -> bool:
        body = domain_body(customer, f"Writer {number}")
        try:
            await store.replace(
                customer, "domain", "fin", body, if_match=first.etag.root, updated_by=by
            )
        except StaleVersionError as exc:
            assert exc.reason == "admin_config_modified"
            return False
        return True

    assert sum(await asyncio.gather(*(replace(n) for n in range(8)))) == 1
    stored = await store.get(customer, "domain", "fin")
    assert stored is not None
    assert stored.version.root == 2


async def check_missing_is_not_found(make: Make) -> None:
    store, customer = make(cloud="commercial"), new_customer()
    by = actor(customer)
    assert await store.get(customer, "domain", "fin") is None
    with pytest.raises(NotFoundError) as caught:
        await store.replace(
            customer, "domain", "fin", domain_body(customer), if_match="x", updated_by=by
        )
    assert caught.value.reason == "admin_config_not_found"
    with pytest.raises(NotFoundError):
        await store.retire(customer, "domain", "fin", if_match="x", updated_by=by)


async def check_invalid_input_writes_nothing(make: Make) -> None:
    store, customer = make(cloud="commercial"), new_customer()
    by, body = actor(customer), domain_body(customer)
    wrong: tuple[tuple[str, str, dict[str, Any], str], ...] = (
        ("budget", "fin", body, by),
        ("tenant", "fin", body, by),
        ("domain", "bad/id", body, by),
        ("domain", "fin", body, "someone"),
        ("domain", "fin", body, actor(new_customer())),
        ("domain", "fin", domain_body(new_customer()), by),
        ("domain", "fin", {**body, "classification": "unheard-of"}, by),
    )
    for kind, config_id, invalid, who in wrong:
        with pytest.raises(InvalidSchemaError):
            await store.create(customer, kind, config_id, invalid, updated_by=who)
    assert await store.list_by_kind(customer, "domain", include_retired=True) == []
    assert await store.list_by_kind(customer, "budget", include_retired=True) == []
    await store.create(customer, "domain", "fin", body, updated_by=by)  # the valid one is accepted


async def check_cloud_option_is_enforced(make: Make) -> None:
    store, customer = make(cloud="government"), new_customer()
    with pytest.raises(InvalidSchemaError) as caught:
        await store.create(
            customer, "domain", "fin", domain_body(customer), updated_by=actor(customer)
        )
    assert caught.value.reason == "cross_cloud"


async def check_list_order_limit_and_status(make: Make) -> None:
    """Code point order, and the limit applies after the order and the status filter."""
    store, customer = make(cloud="commercial"), new_customer()
    by, body = actor(customer), domain_body(customer)
    ids = ["b", "a", "B", "a.b", "a-b", "_x", "10", "9", "a:b", "ab"]
    for config_id in ids:
        created = await store.create(customer, "domain", config_id, body, updated_by=by)
        if config_id in ("10", "ab"):
            await store.retire(
                customer, "domain", config_id, if_match=created.etag.root, updated_by=by
            )
    active = sorted(set(ids) - {"10", "ab"})
    assert _ids(await store.list_by_kind(customer, "domain")) == active
    assert _ids(await store.list_by_kind(customer, "domain", limit=3)) == active[:3]
    every = await store.list_by_kind(customer, "domain", include_retired=True)
    assert _ids(every) == sorted(ids)
    for limit in (0, 1001):
        with pytest.raises(InvalidSchemaError):
            await store.list_by_kind(customer, "domain", limit=limit)


async def check_customers_and_kinds_are_isolated(make: Make) -> None:
    store, customer = make(cloud="commercial"), new_customer()
    other = f"{customer}-x"  # shares the prefix
    mine = await store.create(
        customer, "domain", "shared", domain_body(customer), updated_by=actor(customer)
    )
    theirs = await store.create(
        other, "domain", "shared", domain_body(other), updated_by=actor(other)
    )
    setting = await store.create(
        customer, "system_setting", "shared", setting_body(), updated_by=actor(customer)
    )
    await store.create(other, "domain", "extra", domain_body(other), updated_by=actor(other))
    assert await store.list_by_kind(customer, "domain") == [mine]
    assert await store.list_by_kind(customer, "system_setting") == [setting]
    assert await store.get(customer, "domain", "extra") is None
    assert await store.get(customer, "budget", "shared") is None
    assert await store.get(other, "domain", "shared") == theirs
    with pytest.raises(StaleVersionError):  # the etag of another customer's document
        await store.retire(
            customer,
            "domain",
            "shared",
            if_match=theirs.etag.root,
            updated_by=actor(customer),
        )


async def check_explicit_nulls_survive(make: Make) -> None:
    store, customer = make(cloud="commercial"), new_customer()
    created = await store.create(
        customer, "system_setting", "mcp_server", setting_body(), updated_by=actor(customer)
    )
    assert await store.get(customer, "system_setting", "mcp_server") == created
    body = created.body.model_dump(mode="json")["mcp_server"]
    assert (body["credential"], body["resource_id"]) == (None, None)


CHECKS: dict[str, Check] = {
    "lifecycle": check_lifecycle,
    "retired_is_final": check_retired_is_final,
    "create_only": check_create_only,
    "stale_etag": check_stale_etag,
    "etag_survives_the_http_headers": check_etag_survives_the_http_headers,
    "storage_decides_the_etag": check_storage_decides_the_etag,
    "one_winner_per_etag": check_one_winner_per_etag,
    "missing_is_not_found": check_missing_is_not_found,
    "invalid_input_writes_nothing": check_invalid_input_writes_nothing,
    "cloud_option_is_enforced": check_cloud_option_is_enforced,
    "list_order_limit_and_status": check_list_order_limit_and_status,
    "customers_and_kinds_are_isolated": check_customers_and_kinds_are_isolated,
    "explicit_nulls_survive": check_explicit_nulls_survive,
}
