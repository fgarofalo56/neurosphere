"""``UnityLineagePushConnector``: NeuroSphere's agent-to-data lineage into Unity Catalog (PRP-121).

The ``lineage_push`` write connector (manifest ``unity-catalog-lineage-push``) behind the one
action executor: ``dry_run`` lists every object it would create by name and writes nothing;
``apply`` creates them (external metadata objects first, then relationships) and, when a create
fails part way, removes what it created and reports ``apply_failed_restored``; ``verify`` reads
the objects and their relationships back and passes only on an exact match
(``compare_read_back``); ``rollback`` removes only the objects this export planned, by name.
Nothing NeuroSphere did not create is read for deletion, edited or removed: every name carries
the export digest (``neurosphere_core.catalog.lineage_export.metadata_name``).

Transport: :class:`UnityLineageApi`, a port. Learn documents the operations as Databricks CLI
commands (external-metadata create, get, delete; external-lineage create, list, delete; Public
Preview) but their REST paths and request fields are documented only on docs.databricks.com,
which was not verified (docs/connectors/verification/unity-catalog.md). So NO HTTP
implementation ships: the connector is tested against fakes, and the worker registers it only
once a verified transport exists (``neurosphere_workers.actions.lineage_push``).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final, Literal, Protocol, runtime_checkable

from neurosphere_connector import build_manifest
from neurosphere_connector.write import (
    ApplyResult,
    DryRunResult,
    OperationCheck,
    RollbackResult,
    VerifyResult,
    WriteRequest,
)
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest, Granularity
from neurosphere_core.actions.targets import UNITY_LINEAGE_CONNECTOR
from neurosphere_core.catalog.lineage_export import (
    TARGET_ENTITY_TYPES,
    ObjectRef,
    ParsedExport,
    PlannedObject,
    compare_read_back,
    parse_export_diff,
)
from neurosphere_core.errors import CapabilityUnavailableError, StaleVersionError

__all__ = [
    "AGENT_ENTITY_TYPE",
    "LINEAGE_TARGET_MISMATCH",
    "SYSTEM_TYPE",
    "UnityLineageApi",
    "UnityLineagePushConnector",
    "lineage_target_id",
    "lineage_target_version",
]

#: External metadata ``SYSTEM_TYPE`` (the CLI's documented values include ``OTHER``; ``Custom``
#: is not among them) and ``ENTITY_TYPE`` for an agent.
SYSTEM_TYPE: Final = "OTHER"
AGENT_ENTITY_TYPE: Final = "agent"
LINEAGE_TARGET_MISMATCH: Final = "lineage_target_mismatch"
ALREADY_PUSHED: Final = "lineage_export_already_pushed"
APPLY_FAILED_RESTORED: Final = "apply_failed_restored"
APPLY_FAILED_RESTORE_FAILED: Final = "apply_failed_restore_failed"
_ENTITY_TYPE: Final = TARGET_ENTITY_TYPES["unity_catalog"]
_DESCRIPTION: Final = "NeuroSphere agent (lineage push-back)"

Direction = Literal["UPSTREAM", "DOWNSTREAM"]


@runtime_checkable
class UnityLineageApi(Protocol):
    """The six documented operations (CLI names in the docstrings). Errors raise; bodies never."""

    async def create_external_metadata(
        self, name: str, *, system_type: str, entity_type: str, description: str
    ) -> None:
        """``external-metadata create-external-metadata NAME SYSTEM_TYPE ENTITY_TYPE``."""
        ...

    async def external_metadata_exists(self, name: str) -> bool:
        """``external-metadata get-external-metadata NAME`` (False when not found)."""
        ...

    async def delete_external_metadata(self, name: str) -> None:
        """``external-metadata delete-external-metadata NAME``."""
        ...

    async def create_relationship(self, source: ObjectRef, target: ObjectRef) -> None:
        """``external-lineage create-external-lineage-relationship SOURCE TARGET``."""
        ...

    async def list_relationships(
        self, obj: ObjectRef, direction: Direction
    ) -> Sequence[tuple[ObjectRef, ObjectRef]]:
        """``external-lineage list-external-lineage-relationships`` (``object``, ``direction``)."""
        ...

    async def delete_relationship(self, source: ObjectRef, target: ObjectRef) -> None:
        """``external-lineage delete-external-lineage-relationship`` (``source``, ``target``)."""
        ...


def lineage_target_id(cloud: str, customer_id: str, export_id: str) -> str:
    """``TargetRef.canonical_id`` of a Unity lineage push (``cloud:customer:unity_catalog:...``)."""
    return f"{cloud}:{customer_id}:unity_catalog:lineage_export:{export_id}"


def lineage_target_version(digest: str) -> str:
    return f"lineage-export-{digest[:32]}"


def _mismatch(detail: str) -> CapabilityUnavailableError:
    return CapabilityUnavailableError(LINEAGE_TARGET_MISMATCH, detail)


class UnityLineagePushConnector:
    """A real write connector over :class:`UnityLineageApi` for ONE cloud (Commercial only)."""

    def __init__(self, api: UnityLineageApi, *, cloud: str = "commercial") -> None:
        if cloud != "commercial":
            raise ValueError("Unity Catalog lineage push is not built for Government")
        self._api = api
        self._cloud = cloud
        self._manifest = build_manifest(
            name=UNITY_LINEAGE_CONNECTOR,
            version="1.0.0",
            capabilities=[],
            supported_clouds=["commercial"],
            granularity=Granularity(time_grain="event", subject_level="unknown"),
            write_actions=["lineage_push"],
            auth_mode="managed_identity",
        )

    @property
    def manifest(self) -> ConnectorManifest:
        return self._manifest

    @property
    def advisory(self) -> bool:
        return False

    # -- shared checks --------------------------------------------------------------------

    def _parsed(self, request: WriteRequest) -> ParsedExport:
        parsed = parse_export_diff(request.proposed_diff)
        export = parsed.export
        if export.target_system != "unity_catalog" or request.target.entity_type != _ENTITY_TYPE:
            raise _mismatch("the export is not for Unity Catalog")
        if export.cloud.root != self._cloud:
            raise _mismatch("the export belongs to another cloud")
        expected = lineage_target_id(export.cloud.root, export.customer_id.root, export.export_id)
        if request.target.canonical_id != expected:
            raise _mismatch("the target does not name this export")
        if request.target_version != lineage_target_version(parsed.digest):
            raise StaleVersionError("the export changed since it was confirmed")
        return parsed

    async def _present(self, plan: Sequence[PlannedObject]) -> list[str]:
        return [
            p.name
            for p in plan
            if p.kind == "external_metadata" and await self._api.external_metadata_exists(p.name)
        ]

    # -- WriteConnector ---------------------------------------------------------------------

    async def dry_run(self, request: WriteRequest) -> DryRunResult:
        """Plan only: names every object to create; refuses an export pushed before."""
        parsed = self._parsed(request)
        if await self._present(parsed.plan):
            raise StaleVersionError(ALREADY_PUSHED)
        return DryRunResult(
            target=request.target,
            target_version=request.target_version,
            planned_diff=request.proposed_diff,
            would_change=bool(parsed.plan),
        )

    async def apply(self, request: WriteRequest) -> ApplyResult:
        parsed = self._parsed(request)
        created: list[PlannedObject] = []
        try:
            for item in parsed.plan:
                if item.kind == "external_metadata":
                    await self._api.create_external_metadata(
                        item.name,
                        system_type=SYSTEM_TYPE,
                        entity_type=AGENT_ENTITY_TYPE,
                        description=_DESCRIPTION,
                    )
                else:
                    assert item.source is not None and item.target is not None
                    await self._api.create_relationship(item.source, item.target)
                created.append(item)
        except Exception:
            restored = await self._remove(created)
            reason = APPLY_FAILED_RESTORED if restored else APPLY_FAILED_RESTORE_FAILED
            raise CapabilityUnavailableError(reason, "a lineage create failed") from None
        return ApplyResult(
            target=request.target,
            version_before=request.target_version,
            version_after=request.target_version,
            applied_diff=request.proposed_diff,
            rollback_token=parsed.export.export_id,
        )

    async def _observed(
        self, plan: Sequence[PlannedObject]
    ) -> tuple[list[str], set[tuple[str, str]]]:
        objects = await self._present(plan)
        relationships: set[tuple[str, str]] = set()
        for name in objects:
            ref = ObjectRef(kind="external_metadata", name=name)
            for direction in ("UPSTREAM", "DOWNSTREAM"):
                for source, target in await self._api.list_relationships(ref, direction):
                    relationships.add((source.name, target.name))
        return objects, relationships

    async def verify(self, request: WriteRequest) -> VerifyResult:
        parsed = self._parsed(request)
        objects, relationships = await self._observed(parsed.plan)
        result = compare_read_back(parsed.plan, objects, relationships)
        observed = {
            "objects": sorted(objects),
            "relationships": sorted(f"{a} -> {b}" for a, b in relationships),
            "missing": list(result.missing),
            "unexpected": list(result.unexpected),
        }
        checks = (
            OperationCheck(op="test", path="/export_digest", matched=True, observed=parsed.digest),
            OperationCheck(
                op="add",
                path="/plan",
                matched=result.matched,
                observed={"missing": len(result.missing), "unexpected": len(result.unexpected)},
            ),
        )
        return VerifyResult(
            target=request.target,
            requested_diff=request.proposed_diff,
            observed_state=observed,
            observed_version=request.target_version,
            checks=checks,
        )

    async def _remove(self, items: Sequence[PlannedObject]) -> bool:
        """Delete the given planned objects, relationships first. True when all are gone."""
        ok = True
        for item in sorted(items, key=lambda p: p.kind != "relationship"):
            try:
                if item.kind == "relationship":
                    assert item.source is not None and item.target is not None
                    await self._api.delete_relationship(item.source, item.target)
                else:
                    await self._api.delete_external_metadata(item.name)
            except Exception:
                ok = False
        return ok

    async def rollback(self, applied: ApplyResult) -> RollbackResult:
        """Remove what this export created (only its planned names that exist)."""
        parsed = parse_export_diff(applied.applied_diff)
        objects, relationships = await self._observed(parsed.plan)
        present = [
            p
            for p in parsed.plan
            if (p.kind == "external_metadata" and p.name in objects)
            or (
                p.kind == "relationship"
                and p.source is not None
                and p.target is not None
                and (p.source.name, p.target.name) in relationships
            )
        ]
        if not present:
            return RollbackResult(target=applied.target, status="not_needed")
        if not await self._remove(present):
            raise CapabilityUnavailableError("rollback_failed", "a lineage delete failed")
        return RollbackResult(
            target=applied.target, status="rolled_back", version_after=applied.version_before
        )
