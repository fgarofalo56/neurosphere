"""Tier-to-controls table (PRP-128 item 4).

Maps a risk-tier token the customer recorded (PRP-127, PRP-110 ``RiskTierDetermination.tier``) to
library control ids a customer may review. It is a reading aid, never an obligation and never a
determination: NeuroSphere does not derive, suggest or check a tier, and nothing here says a tier
needs a control. The data lives in ``tier_obligations.yaml`` next to this module, outside
``compliance/library/`` because the library loader reads every YAML file there.

Load rules: every framework id is a library framework, every control id exists in the loaded
library and belongs to that framework, a tier appears once per framework, and the statement and
every source term pass the no-claim scanner.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Final

import yaml

from neurosphere_core.compliance.claims import scan_for_claims
from neurosphere_core.compliance.loader import load_library
from neurosphere_core.compliance.models import ControlLibrary

__all__ = [
    "STATEMENT",
    "TIER_MAP_FILE",
    "TierMap",
    "TierMapLoadError",
    "TierRow",
    "controls_for",
    "load_tier_map",
]

TIER_MAP_FILE: Final = Path(__file__).parent / "tier_obligations.yaml"
#: The sentence every consumer shows next to the table's controls.
STATEMENT: Final = (
    "Controls a customer may review for a system it has recorded at this tier; "
    "not an obligation or a determination."
)
_TIER = re.compile(r"^[a-z][a-z_]{0,31}$")
_FORBIDDEN = re.compile(r"\b(requir\w*|appl(?:y|ies)|must|mandatory|obligat(?:ed|ory))\b", re.I)


class TierMapLoadError(ValueError):
    """The tier table failed to load; the message names the framework and tier."""


@dataclass(frozen=True, slots=True)
class TierRow:
    framework_id: str
    tier: str
    source_term: str
    source_url: str
    source_retrieved: str
    control_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TierMap:
    statement: str
    rows: tuple[TierRow, ...]

    def frameworks(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(r.framework_id for r in self.rows))

    def row(self, framework_id: str, tier: str) -> TierRow | None:
        return next(
            (r for r in self.rows if r.framework_id == framework_id and r.tier == tier), None
        )

    def controls_for(self, framework_id: str, tier: str) -> tuple[str, ...]:
        """Control ids listed for ``tier`` under ``framework_id``; empty when there is no row."""
        row = self.row(framework_id, tier)
        return () if row is None else row.control_ids


def _fail(message: str) -> TierMapLoadError:
    return TierMapLoadError(f"tier_obligations.yaml: {message}")


def _text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _fail(f"{where} must be a non-empty string")
    return value.strip()


def _clean(text: str, where: str) -> None:
    found = scan_for_claims(text)
    if found:
        raise _fail(f"{where} makes a claim: {found[0]}")
    if _FORBIDDEN.search(text):
        raise _fail(f"{where} reads as an obligation: {text!r}")


def _table(table: Any, library: ControlLibrary) -> list[TierRow]:
    if not isinstance(table, dict):
        raise _fail("every table must be a mapping")
    fid = _text(table.get("framework_id"), "framework_id")
    framework = library.framework(fid)
    if framework is None:
        raise _fail(f"{fid}: unknown framework id (no library file)")
    own = {m.control.control_id for m in framework.controls}
    url = _text(table.get("source_url"), f"{fid}.source_url")
    retrieved = _text(table.get("source_retrieved"), f"{fid}.source_retrieved")
    tiers = table.get("tiers")
    if not isinstance(tiers, list) or not tiers:
        raise _fail(f"{fid}: tiers must be a non-empty list")
    rows: list[TierRow] = []
    for entry in tiers:
        if not isinstance(entry, dict):
            raise _fail(f"{fid}: every tier must be a mapping")
        tier = _text(entry.get("tier"), f"{fid}.tier")
        where = f"{fid}/{tier}"
        if not _TIER.match(tier):
            raise _fail(f"{where}: tier token is not a lowercase token")
        if any(r.tier == tier for r in rows):
            raise _fail(f"{where}: tier listed twice")
        term = _text(entry.get("source_term"), f"{where}.source_term")
        _clean(term, f"{where}.source_term")
        ids = entry.get("controls")
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise _fail(f"{where}: controls must be a non-empty list of control ids")
        if len(ids) != len(set(ids)):
            raise _fail(f"{where}: a control id is listed twice")
        for cid in ids:
            mapped = library.control(cid)
            if mapped is None:
                raise _fail(f"{where}: unknown control id {cid!r}")
            if cid not in own:
                raise _fail(f"{where}: control id {cid!r} belongs to another framework")
            _clean(mapped.control.title, f"{where}: label of {cid}")
        rows.append(TierRow(fid, tier, term, url, retrieved, tuple(ids)))
    return rows


def load_tier_map(library: ControlLibrary, path: Path | str | None = None) -> TierMap:
    """Load and validate the tier table against ``library``; raises ``TierMapLoadError``."""
    source = Path(path) if path is not None else TIER_MAP_FILE
    try:
        doc = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise _fail(f"cannot read YAML: {exc}") from exc
    if not isinstance(doc, dict):
        raise _fail("top level must be a mapping")
    statement = _text(doc.get("statement"), "statement")
    if statement != STATEMENT:
        raise _fail("statement must be the fixed sentence (see STATEMENT)")
    _clean(statement, "statement")
    tables = doc.get("tables")
    if not isinstance(tables, list) or not tables:
        raise _fail("tables must be a non-empty list")
    rows: list[TierRow] = []
    seen: set[str] = set()
    for table in tables:
        found = _table(table, library)
        fid = found[0].framework_id
        if fid in seen:
            raise _fail(f"{fid}: framework listed twice")
        seen.add(fid)
        rows += found
    return TierMap(statement=statement, rows=tuple(rows))


@cache
def _shipped() -> TierMap:
    return load_tier_map(load_library())


def controls_for(framework_id: str, tier: str) -> tuple[str, ...]:
    """Control ids of the shipped table for ``tier`` under ``framework_id`` (cached load)."""
    return _shipped().controls_for(framework_id, tier)
