"""Read-back comparison for a lineage push (PRP-121 criterion 4).

Verify passes only when the target shows EXACTLY the planned objects that belong to this export:
every planned external metadata object and relationship is present, and no relationship touching
one of this export's objects exists that the plan does not list. Objects that are not this
export's (other names) are never compared, read or removed.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from neurosphere_core.catalog.lineage_export.diff import PlannedObject

__all__ = ["ReadBackResult", "Relationship", "compare_read_back"]

#: ``(source name, target name)`` of a relationship as read back.
Relationship = tuple[str, str]


@dataclass(frozen=True, slots=True)
class ReadBackResult:
    matched: bool
    missing: tuple[str, ...]
    unexpected: tuple[str, ...]


def compare_read_back(
    plan: Iterable[PlannedObject],
    observed_objects: Iterable[str],
    observed_relationships: Iterable[Relationship],
) -> ReadBackResult:
    planned = list(plan)
    ours = {p.name for p in planned if p.kind == "external_metadata"}
    want_objects = set(ours)
    want_rel = {
        (p.source.name, p.target.name)
        for p in planned
        if p.kind == "relationship" and p.source is not None and p.target is not None
    }
    seen_objects = set(observed_objects) & ours
    seen_rel = {(a, b) for a, b in observed_relationships if a in ours or b in ours}
    missing = sorted(want_objects - seen_objects) + sorted(
        f"{a} -> {b}" for a, b in want_rel - seen_rel
    )
    unexpected = sorted(f"{a} -> {b}" for a, b in seen_rel - want_rel)
    return ReadBackResult(
        matched=bool(planned) and not missing and not unexpected,
        missing=tuple(missing),
        unexpected=tuple(unexpected),
    )
