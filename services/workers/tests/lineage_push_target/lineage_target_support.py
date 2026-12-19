"""Fakes for the lineage push target tests: an in-memory Unity external lineage store, a
synthetic export and the approval-gated action harness. Synthetic ids only, no network."""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from neurosphere_connector_unity_catalog.lineage_push import (
    lineage_target_id,
    lineage_target_version,
)
from neurosphere_contracts.actions.v1.action_intent import PrerequisiteResult
from neurosphere_contracts.catalog.v1.lineage_edge_export import LineageEdgeExport
from neurosphere_core.actions import (
    ActionCaller,
    ActionService,
    DraftRequest,
    GrantTablePermissionRechecker,
    InMemoryExecutionControl,
    InMemoryIntentStore,
    IntentKey,
    RecordingActionAuditor,
    StoredIntent,
)
from neurosphere_core.catalog.lineage_export import ObjectRef, export_diff, export_digest

HOST = "adb-1000000000000001.1.azuredatabricks.net"
CLOUD = "commercial"
CUSTOMER = "acme"
DOMAIN = f"{CLOUD}:{CUSTOMER}:neurosphere:domain:support"
AGENT = f"{CLOUD}:{CUSTOMER}:foundry:agent:a1"
SOURCE = f"{CLOUD}:{CUSTOMER}:neurosphere:grounding_source:g1"
SINK = f"{CLOUD}:{CUSTOMER}:neurosphere:grounding_source:g2"
_ids = itertools.count(1)


def person(char: str) -> str:
    return f"{CLOUD}:{CUSTOMER}:entra:person:p-{char * 64}"


MAKER_ID = person("b")
APPROVER_ID = person("c")


@dataclass
class FakeUnityLineage:
    """Unity external metadata objects and relationships held in memory."""

    objects: set[str] = field(default_factory=set)
    relationships: set[tuple[ObjectRef, ObjectRef]] = field(default_factory=set)
    drop_after_create: bool = False
    calls: list[str] = field(default_factory=list)

    async def create_external_metadata(
        self, name: str, *, system_type: str, entity_type: str, description: str
    ) -> None:
        self.calls.append(f"create_object:{name}")
        if not self.drop_after_create:
            self.objects.add(name)

    async def external_metadata_exists(self, name: str) -> bool:
        return name in self.objects

    async def delete_external_metadata(self, name: str) -> None:
        self.calls.append(f"delete_object:{name}")
        self.objects.discard(name)

    async def create_relationship(self, source: ObjectRef, target: ObjectRef) -> None:
        self.calls.append(f"create_rel:{source.name}->{target.name}")
        if not self.drop_after_create:
            self.relationships.add((source, target))

    async def list_relationships(
        self, obj: ObjectRef, direction: str
    ) -> Sequence[tuple[ObjectRef, ObjectRef]]:
        if direction == "UPSTREAM":
            return [(s, t) for s, t in self.relationships if t == obj]
        return [(s, t) for s, t in self.relationships if s == obj]

    async def delete_relationship(self, source: ObjectRef, target: ObjectRef) -> None:
        self.calls.append(f"delete_rel:{source.name}->{target.name}")
        self.relationships.discard((source, target))

    @property
    def writes(self) -> list[str]:
        return [c for c in self.calls if c.startswith(("create", "delete"))]


def export(*, cloud: str = CLOUD, extra_ref: str | None = None) -> LineageEdgeExport:
    def edge(target: str, rel: str, ref: str) -> dict[str, Any]:
        return {
            "source_id": AGENT.replace(CLOUD, cloud, 1),
            "target_id": target.replace(CLOUD, cloud, 1),
            "relation_type": rel,
            "external_target_ref": ref,
            "status": "asserted",
            "evidence_ids": [],
        }

    edges = [
        edge(SOURCE, "reads", "main.sales.orders"),
        edge(SINK, "writes", extra_ref or "main.sales.summary"),
    ]
    return LineageEdgeExport.model_validate(
        {
            "schema_version": "1.0.0",
            "export_id": "lx-synthetic-w1",
            "cloud": cloud,
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN.replace(CLOUD, cloud, 1),
            "target_system": "unity_catalog",
            "edges": edges,
            "generated_at": "2026-12-19T09:00:00Z",
        }
    )


def draft_request(doc: LineageEdgeExport | None = None) -> DraftRequest:
    doc = doc or export()
    return DraftRequest.model_validate(
        {
            "action_kind": "lineage_push",
            "target": {
                "canonical_id": lineage_target_id(
                    doc.cloud.root, doc.customer_id.root, doc.export_id
                ),
                "entity_type": "unity_lineage",
            },
            "target_version": lineage_target_version(export_digest(doc)),
            "proposed_diff": export_diff(doc).model_dump(
                mode="json", by_alias=True, exclude_unset=True
            ),
            "evidence": [],
            "idempotency_key": f"lx-test-key-{next(_ids):04d}",
            "channel": "rest",
            "dry_run": False,
        }
    )


def caller(principal_id: str, char: str) -> ActionCaller:
    return ActionCaller.model_validate(
        {
            "principal_id": principal_id,
            "actor": {
                "principal_pseudonym": f"p-{char * 64}",
                "principal_kind": "user",
                "on_behalf_of": None,
            },
            "scope_hash": "sha256:" + char * 64,
            "correlation_id": "corr-lx-test",
            "channel": "rest",
        }
    )


_PASSED = PrerequisiteResult.model_validate(
    {
        "check_id": "actor_permission",
        "status": "passed",
        "detail": None,
        "evaluated_at": "2026-12-19T09:00:00Z",
        "evidence_ids": [],
    }
)


@dataclass
class Harness:
    """The real ``ActionService`` with maker and approver grants."""

    store: InMemoryIntentStore = field(default_factory=InMemoryIntentStore)
    auditor: RecordingActionAuditor = field(default_factory=RecordingActionAuditor)
    rechecker: GrantTablePermissionRechecker = field(default_factory=GrantTablePermissionRechecker)
    control: InMemoryExecutionControl = field(default_factory=InMemoryExecutionControl)
    service: ActionService = field(init=False)

    def __post_init__(self) -> None:
        self.service = ActionService(
            self.store,
            auditor=self.auditor,
            rechecker=self.rechecker,
            execution_control=self.control,
        )
        self.rechecker.grant(MAKER_ID, CUSTOMER, DOMAIN, "action.execute")
        self.rechecker.grant(APPROVER_ID, CUSTOMER, DOMAIN, "action.approve")
        self.rechecker.grant(MAKER_ID, CUSTOMER, DOMAIN, "action.approve")

    async def awaiting(self, request: DraftRequest | None = None) -> tuple[IntentKey, str, str]:
        """Draft -> validated -> confirmed (approval required): key, hash, target version."""
        maker = caller(MAKER_ID, "b")
        drafted = await self.service.draft(
            maker, request or draft_request(), customer_id=CUSTOMER, domain_id=DOMAIN
        )
        validated = await self.service.record_validation(drafted.stored.key, maker, [_PASSED])
        presented = await self.service.present_confirmation(validated.key, maker)
        bound = presented.intent.confirmation_hash
        assert bound is not None
        waiting = await self.service.confirm(
            presented.key,
            maker,
            confirmation_hash=bound.root,
            current_target_version=presented.intent.target_version,
            requires_approval=True,
            advisory=False,
        )
        assert waiting.state == "awaiting_approval"
        await self.service.link_review_item(waiting.key, str(uuid.UUID(int=0x9000 + next(_ids))))
        return waiting.key, bound.root, presented.intent.target_version

    async def approved(self, request: DraftRequest | None = None) -> IntentKey:
        key, bound, version = await self.awaiting(request)
        done = await self.service.apply_approval(
            key,
            caller(APPROVER_ID, "c"),
            approved=True,
            approved_confirmation_hash=bound,
            current_target_version=version,
        )
        assert done.state == "executing"
        return done.key

    async def current(self, key: IntentKey) -> StoredIntent:
        return await self.service.get(key)
