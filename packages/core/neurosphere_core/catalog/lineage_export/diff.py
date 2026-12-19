"""The ``lineage_push`` diff: export, digest and the named objects a push would create.

The diff is a JSON Patch with exactly three operations, in this order:

1. ``test /export_digest`` = :func:`export_digest` of the export (the confirmation hash covers the
   diff, so it binds this digest: a changed edge set is a different diff and a new confirmation);
2. ``add /lineage_export`` = the ``LineageEdgeExport`` document;
3. ``add /plan`` = every object the push would create, by name (:func:`plan_for`).

:func:`parse_export_diff` re-validates all three and recomputes digest and plan, so a hand-built
diff whose digest or plan does not match its export is refused (``lineage_export_diff_invalid``).

Unity Catalog naming (docs/connectors/verification/unity-catalog.md): each agent is one external
metadata object named ``ns_<export digest 12>_<agent hash 12>`` (lowercase, no period, so it is a
valid Unity name and identifiably NeuroSphere's and this export's). A ``reads`` edge is a
relationship table -> agent object; a ``writes`` edge is agent object -> table. Read-back and
rollback touch only these names. Purview has no plan: its push target is not built.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from typing import Any, Final, Literal

from neurosphere_contracts.actions.v1.action_intent import PatchOperation, ProposedDiff
from neurosphere_contracts.catalog.v1.lineage_edge_export import LineageEdgeExport
from pydantic import BaseModel, ConfigDict, ValidationError

from neurosphere_core.catalog.lineage_export.build import export_digest
from neurosphere_core.errors import InvalidSchemaError

__all__ = [
    "DIFF_INVALID",
    "NAME_PREFIX",
    "ObjectRef",
    "ParsedExport",
    "PlannedObject",
    "export_diff",
    "metadata_name",
    "parse_export_diff",
    "plan_for",
]

DIFF_INVALID: Final = "lineage_export_diff_invalid"
NAME_PREFIX: Final = "ns_"
_PATHS: Final = ("/export_digest", "/lineage_export", "/plan")


class ObjectRef(BaseModel):
    """One end of a relationship: a Unity table (three-level name) or an external metadata
    object."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["table", "external_metadata"]
    name: str


class PlannedObject(BaseModel):
    """An object a push creates: ``external_metadata`` (``name`` only) or ``relationship``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["external_metadata", "relationship"]
    name: str
    source: ObjectRef | None = None
    target: ObjectRef | None = None
    #: The NeuroSphere edge the object stands for (relationships) or the agent (metadata).
    canonical_id: str


class ParsedExport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    export: LineageEdgeExport
    digest: str
    plan: tuple[PlannedObject, ...]


def metadata_name(digest: str, agent_id: str) -> str:
    agent = hashlib.sha256(agent_id.encode()).hexdigest()[:12]
    return f"{NAME_PREFIX}{digest[:12]}_{agent}"


def plan_for(export: LineageEdgeExport, digest: str | None = None) -> tuple[PlannedObject, ...]:
    """Every object the push would create, metadata first, in a deterministic order."""
    if export.target_system != "unity_catalog":
        return ()
    bound = digest or export_digest(export)
    agents = sorted({e.source_id for e in export.edges})
    names = {a: metadata_name(bound, a) for a in agents}
    out: list[PlannedObject] = [
        PlannedObject(kind="external_metadata", name=names[a], canonical_id=a) for a in agents
    ]
    seen: set[str] = set()
    for edge in export.edges:
        table = ObjectRef(kind="table", name=edge.external_target_ref.root)
        agent = ObjectRef(kind="external_metadata", name=names[edge.source_id])
        source, target = (table, agent) if edge.relation_type == "reads" else (agent, table)
        name = f"{source.name} -> {target.name}"
        if name in seen:
            continue  # two grounding sources point at one table: one relationship
        seen.add(name)
        out.append(
            PlannedObject(
                kind="relationship",
                name=name,
                source=source,
                target=target,
                canonical_id=f"{edge.source_id}|{edge.relation_type}|{edge.target_id}",
            )
        )
    return tuple(out)


def export_diff(export: LineageEdgeExport) -> ProposedDiff:
    digest = export_digest(export)
    plan = [p.model_dump(mode="json", exclude_none=True) for p in plan_for(export, digest)]
    return ProposedDiff(
        format="json_patch",
        operations=[
            PatchOperation(op="test", path="/export_digest", value=digest),
            PatchOperation(op="add", path="/lineage_export", value=export.model_dump(mode="json")),
            PatchOperation(op="add", path="/plan", value=plan),
        ],
    )


def _invalid(detail: str) -> InvalidSchemaError:
    return InvalidSchemaError(detail, reason=DIFF_INVALID)


def parse_export_diff(diff: ProposedDiff | Mapping[str, Any]) -> ParsedExport:
    """The export, its digest and plan; ``InvalidSchemaError`` unless all three agree."""
    try:
        parsed = diff if isinstance(diff, ProposedDiff) else ProposedDiff.model_validate(diff)
    except ValidationError:
        raise _invalid("the diff is not a JSON Patch") from None
    ops: Sequence[PatchOperation] = parsed.operations
    if len(ops) != 3 or tuple(o.path for o in ops) != _PATHS:
        raise _invalid("a lineage_push diff has exactly export_digest, lineage_export and plan")
    if (ops[0].op, ops[1].op, ops[2].op) != ("test", "add", "add"):
        raise _invalid("unexpected operation in a lineage_push diff")
    try:
        export = LineageEdgeExport.model_validate(ops[1].value)
    except ValidationError:
        raise _invalid("the lineage export does not match its contract") from None
    digest = export_digest(export)
    if ops[0].value != digest:
        raise _invalid("the export digest does not match the export")
    plan = plan_for(export, digest)
    expected = [p.model_dump(mode="json", exclude_none=True) for p in plan]
    if ops[2].value != expected:
        raise _invalid("the plan does not match the export")
    return ParsedExport(export=export, digest=digest, plan=plan)
