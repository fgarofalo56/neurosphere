"""A connector-runner world with the real purview connector and label binding (fakes only).

The vendor is a synthetic Purview account behind ``httpx.MockTransport`` that records every
request; the managed identity is a fake credential factory. No network and no real ids.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import httpx
from connector_runner_role.connector_runner_support import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    DOMAIN,
    World,
    run_once,
)
from neurosphere_connector_purview import DESCRIPTOR
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.catalog.protocol import EdgeFilter
from neurosphere_core.catalog.repo.documents import parse_entity
from neurosphere_core.paging import PageRequest
from neurosphere_workers.connector_runner import BindingDiscovery, RunnerPorts
from neurosphere_workers.projections.labels import BINDING

__all__ = ["BLOB", "CUSTOMER", "DOMAIN", "FAKE_TOKEN", "SQL", "Account", "LabelWorld", "labels_of"]

_VALID = (
    Path(__file__).resolve().parents[4] / "packages/contracts/schemas/catalog/v1/examples/valid"
)
BLOB = "https://storesynthetic.blob.core.windows.net/finance/ledger"
SQL = "mssql://srv-synthetic.database.windows.net/db/dbo/customers"
FAKE_TOKEN = "tok" + "-SYNTHETIC-" + "2" * 16


class Account:
    """A synthetic Purview account; tests edit ``assets`` and ``lineage`` between runs."""

    def __init__(self) -> None:
        self.assets: list[dict[str, Any]] = [
            {"id": "g-blob", "qualifiedName": BLOB, "classification": ["FIN.CLASS"], "label": []},
            {"id": "g-sql", "qualifiedName": SQL, "classification": [], "label": ["Gold"]},
            {"id": "g-other", "qualifiedName": "https://x.example/none", "classification": ["Z"]},
        ]
        self.lineage = [("g-blob", "g-proc"), ("g-proc", "g-sql")]
        self.status: dict[str, int] = {}
        self.pages = 1
        self.requests: list[httpx.Request] = []
        self._served = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        for fragment, code in self.status.items():
            if fragment in path:
                return httpx.Response(code, json={"errorMessage": "SYNTHETIC-BODY"})
        if path.endswith("/search/query"):
            self._served += 1
            page: dict[str, Any] = {"value": self.assets}
            if self._served % self.pages != 0:
                page["continuationToken"] = "more"
            return httpx.Response(200, json=page)
        if "/atlas/v2/lineage/" in path:
            rels = [{"fromEntityId": a, "toEntityId": b} for a, b in self.lineage]
            return httpx.Response(200, json={"relations": rels, "guidEntityMap": {}})
        return httpx.Response(404)


class _Access:
    def __init__(self) -> None:
        self.token = FAKE_TOKEN
        self.expires_on = 4_102_444_800


class _Credential:
    def get_token(self, *_scopes: str) -> _Access:
        return _Access()

    def close(self) -> None:
        return None


class LabelWorld(World):
    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.account = Account()
        self.http = self.account
        self.credential_ok = True

    def ports(self) -> RunnerPorts:
        def factory(_authority: str, _client: str | None, /) -> _Credential:
            if not self.credential_ok:
                raise RuntimeError(f"no token {FAKE_TOKEN}")
            return _Credential()

        return dataclasses.replace(super().ports(), credential_factory=factory)

    def config(self, *, settings: dict[str, Any] | None = None) -> ConnectorConfig:
        return ConnectorConfig.model_validate(
            {
                "schema_version": "1.0.0",
                "connector_id": "purview-a",
                "connector_kind": "purview",
                "domain_ids": [DOMAIN],
                "settings": {"account_name": "acct-synthetic", "read_lineage": True}
                if settings is None
                else settings,
                "credential": {"kind": "managed_identity"},
                "enabled": True,
            }
        )

    async def run(self, config: ConnectorConfig | None = None) -> None:
        # Every run is due: the fake clock moves past the connector's interval first.
        self.clock.advance(7 * 3600)
        runner = self.runner(
            [DESCRIPTOR],
            [config or self.config()],
            bindings=BindingDiscovery(found={"purview": BINDING}),
        )
        await run_once(runner)

    async def source(self, name: str, ref: str | None, **patch: Any) -> str:
        doc: dict[str, Any] = json.loads(
            (_VALID / "grounding_source.external-labels.json").read_text(encoding="utf-8")
        )
        doc.update(
            id=f"commercial:{CUSTOMER}:foundry:grounding_source:{name}",
            customer_id=CUSTOMER,
            domain_id=DOMAIN,
            version=1,
            etag="e",
            resource_ref=ref,
            external_labels=[],
            sensitivity_categories=[],
            classification="unknown",
            contains_personal_data=None,
        )
        doc.update(patch)
        await self.catalog.create_entity(await self.scopes.get(), parse_entity(doc))
        return str(doc["id"])

    async def get(self, entity_id: str) -> Any:
        return await self.catalog.get_entity(await self.scopes.get(), entity_id)

    async def depends_on(self, entity_id: str) -> list[Any]:
        page = await self.catalog.list_edges_by_node(
            await self.scopes.get(),
            entity_id,
            "out",
            EdgeFilter(relation_types=["depends_on"]),
            PageRequest(page_size=200),
        )
        return list(page.items)


def labels_of(entity: Any, system: str | None = None) -> list[tuple[str, str, str]]:
    return sorted(
        (str(lb.system), str(getattr(lb.label_kind, "root", lb.label_kind)), str(lb.label_id))
        for lb in (entity.external_labels or [])
        if system is None or lb.system == system
    )
