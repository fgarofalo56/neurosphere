"""Support for the lineage push security suite (PRP-121 item 7): a recording Unity lineage store,
synthetic exports, and the real ``ActionService`` with the real executor. Synthetic ids only."""

from __future__ import annotations

import itertools
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from neurosphere_connector.write import WriteTargetRegistry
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
)
from neurosphere_core.actions.targets import ACTION_CONNECTORS
from neurosphere_core.catalog.lineage_export import ObjectRef, export_diff, export_digest
from neurosphere_workers.actions.executor import ActionExecutor
from neurosphere_workers.actions.lineage_push import (
    LineagePushSettings,
    build_lineage_push_targets,
)

HOST = "adb-1000000000000001.1.azuredatabricks.net"
CUSTOMER = "acme"
DOMAIN = "commercial:acme:neurosphere:domain:support"
#: Text a vendor error could carry; it must never reach an audit record or an intent view.
VENDOR_BODY = "SYNTHETIC-VENDOR-BODY"
TOKEN_TEXT = "tok" + "-SYNTHETIC-" + "1" * 16
_ids = itertools.count(1)


def person(char: str) -> str:
    return f"commercial:{CUSTOMER}:entra:person:p-{char * 64}"


MAKER_ID = person("b")
APPROVER_ID = person("c")


@dataclass
class RecordingUnity:
    """A Unity lineage store that records every call; ``fail`` raises a vendor-like error."""

    objects: set[str] = field(default_factory=set)
    relationships: set[tuple[ObjectRef, ObjectRef]] = field(default_factory=set)
    calls: list[str] = field(default_factory=list)
    fail: bool = False

    def _maybe_fail(self) -> None:
        if self.fail:
            raise RuntimeError(f"{VENDOR_BODY} Authorization: Bearer {TOKEN_TEXT}")

    async def create_external_metadata(self, name: str, **_: str) -> None:
        self.calls.append(f"create_object:{name}")
        self._maybe_fail()
        self.objects.add(name)

    async def external_metadata_exists(self, name: str) -> bool:
        self.calls.append(f"get_object:{name}")
        return name in self.objects

    async def delete_external_metadata(self, name: str) -> None:
        self.calls.append(f"delete_object:{name}")
        self.objects.discard(name)

    async def create_relationship(self, source: ObjectRef, target: ObjectRef) -> None:
        self.calls.append(f"create_rel:{source.name}->{target.name}")
        self._maybe_fail()
        self.relationships.add((source, target))

    async def list_relationships(
        self, obj: ObjectRef, direction: str
    ) -> Sequence[tuple[ObjectRef, ObjectRef]]:
        self.calls.append(f"list:{obj.name}")
        if direction == "UPSTREAM":
            return [(s, t) for s, t in self.relationships if t == obj]
        return [(s, t) for s, t in self.relationships if s == obj]

    async def delete_relationship(self, source: ObjectRef, target: ObjectRef) -> None:
        self.calls.append(f"delete_rel:{source.name}->{target.name}")
        self.relationships.discard((source, target))

    @property
    def writes(self) -> list[str]:
        return [c for c in self.calls if c.startswith(("create", "delete"))]


def export(*, cloud: str = "commercial", summary: str = "main.sales.summary") -> LineageEdgeExport:
    agent = f"{cloud}:{CUSTOMER}:foundry:agent:a1"

    def edge(target: str, rel: str, ref: str) -> dict[str, Any]:
        return {
            "source_id": agent,
            "target_id": f"{cloud}:{CUSTOMER}:neurosphere:grounding_source:{target}",
            "relation_type": rel,
            "external_target_ref": ref,
            "status": "asserted",
            "evidence_ids": [],
        }

    return LineageEdgeExport.model_validate(
        {
            "schema_version": "1.0.0",
            "export_id": f"lx-security-{summary.rsplit('.', 1)[-1]}",
            "cloud": cloud,
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN.replace("commercial", cloud, 1),
            "target_system": "unity_catalog",
            "edges": [
                edge("g1", "reads", "main.sales.orders"),
                edge("g2", "writes", summary),
            ],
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
            "idempotency_key": f"lx-security-key-{next(_ids):04d}",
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
            "correlation_id": "corr-lx-security",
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
class Plane:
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
        self.rechecker.grant(MAKER_ID, CUSTOMER, DOMAIN, "action.approve")
        self.rechecker.grant(APPROVER_ID, CUSTOMER, DOMAIN, "action.approve")

    async def awaiting(self, request: DraftRequest | None = None) -> tuple[IntentKey, str, str]:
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
        await self.service.link_review_item(waiting.key, str(uuid.UUID(int=0xA000 + next(_ids))))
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

    def executor(
        self, unity: RecordingUnity | None, *, cloud: str = "commercial"
    ) -> ActionExecutor:
        registry = WriteTargetRegistry()
        settings = LineagePushSettings(enabled=True, unity_workspace_host=HOST)
        build_lineage_push_targets(registry, cloud=cloud, settings=settings, unity_api=unity)
        return ActionExecutor(
            self.service,
            registry,
            execution_control=self.control,
            worker_id="exec-lx-security",
            action_connectors=dict(ACTION_CONNECTORS),
        )

    def audit_text(self) -> str:
        return "\n".join(repr(e) for e in self.auditor.events)
