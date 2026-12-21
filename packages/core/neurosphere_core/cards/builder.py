"""Agent and model cards generated from recorded facts (PRP-131 item 3).

``CardBuilder.build`` reads current facts WITH THE CALLER'S SCOPE and returns a
:class:`~neurosphere_contracts.risk.v1.system_card.SystemCard`. Rules the tests pin:

* every field of the closed catalogue appears, in catalogue order, each with ``source_kind`` and
  ``source_ref`` or ``not_recorded`` with a null value; nothing is typed by a person except the
  two customer-authored fields (a description and an intended use), which are shown as such;
* a fact the reader may not read is ``not_recorded`` exactly like a fact that is not there. The
  only trace is ``scope_note``, which is set from what the reader's PERMISSIONS allow (no risk or
  policy read in the domain) and never from whether data exists, so it cannot reveal a hidden
  record. Counts, hash inputs and truncation flags are computed from what the reader is shown;
* ``export_sha256`` is the SHA-256 of the canonical JSON of ``card_kind``, ``subject_id``, the
  template version, the fields and the scope note. ``generated_at`` and the card id are left out,
  so the same stored facts give the same hash on every call and a changed fact changes it;
* a list is bounded (edges, results, violations); when a bound is hit the card carries a
  ``truncated_*`` field saying so instead of presenting a partial list as complete;
* an Agent id resolves to its ``current_version_id`` and the card says so (``current_version``);
  a version that is missing, unreadable or in another domain is ``not_recorded``, never an error.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from neurosphere_contracts.catalog.v1.agent import Agent
from neurosphere_contracts.catalog.v1.agent_version import AgentVersion
from neurosphere_contracts.catalog.v1.model_deployment import ModelDeployment
from neurosphere_contracts.evaluation.v1.evaluation_result import EvaluationResult
from neurosphere_contracts.evaluation.v1.safety_evaluation_record import SafetyEvaluationRecord
from neurosphere_contracts.risk.v1.system_card import SystemCard

from neurosphere_core.audit.canonical import canonical_json
from neurosphere_core.auth.scope.permissions import Permission
from neurosphere_core.cards.fields import (
    CARD_TEMPLATE_VERSION,
    EVALUATION_DIMENSIONS,
    SCOPE_LIMITED,
    FieldSpec,
    fields_for,
)
from neurosphere_core.cards.sources import (
    CardSources,
    describe_assessment,
    describe_determination,
    describe_safety_record,
    describe_score,
    root,
)
from neurosphere_core.catalog import rules
from neurosphere_core.catalog.protocol import EdgeFilter
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.evaluation.store import judge_config_key
from neurosphere_core.governance.policy.store import ViolationFilters
from neurosphere_core.paging import PageRequest
from neurosphere_core.risk.models import ai_system_canonical_id
from neurosphere_core.scope import IdentityScope

__all__ = ["EDGE_BOUND", "RESULT_BOUND", "SCHEMA_VERSION", "BuiltCard", "CardBuilder"]

SCHEMA_VERSION: Final = "1.0.0"
EDGE_BOUND: Final = 200
RESULT_BOUND: Final = 500
VIOLATION_BOUND: Final = 200
SAFETY_TABLE_LIMIT: Final = 50
_LISTED: Final = 20
_EPOCH: Final = datetime(2000, 1, 1, tzinfo=UTC)
_MAX_VALUE: Final = 2000

Fact = tuple[str, str] | None
"""``(value, source_ref)`` or ``None`` for not recorded."""


@dataclass(frozen=True, slots=True)
class BuiltCard:
    """The card plus what the page shows beside it (all read with the same scope)."""

    card: SystemCard
    safety_records: tuple[SafetyEvaluationRecord, ...]
    safety_truncated: bool
    template_version: str


def _ts(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_VALUE else text[: _MAX_VALUE - 1] + "…"


def _type_of(entity_id: str) -> str:
    parts = entity_id.split(":")
    return parts[3] if len(parts) >= 5 else ""


def _listing(items: Sequence[str]) -> str:
    shown = list(items[:_LISTED])
    more = len(items) - len(shown)
    return "; ".join(shown) + (f"; and {more} more" if more > 0 else "")


class CardBuilder:
    """Generates cards on demand; nothing is stored (the export hash detects later change)."""

    def __init__(self, sources: CardSources) -> None:
        self._s = sources

    @property
    def sources(self) -> CardSources:
        return self._s

    async def build(self, scope: IdentityScope, domain: str, subject_id: str) -> SystemCard | None:
        built = await self.build_with_context(scope, domain, subject_id)
        return None if built is None else built.card

    # -- entry -----------------------------------------------------------------------------

    async def build_with_context(
        self, scope: IdentityScope, domain: str, subject_id: str
    ) -> BuiltCard | None:
        """``None`` when the subject is missing, outside the scope, outside ``domain`` or of a
        kind with no card: one answer for all four, so the caller learns nothing."""
        catalog = self._s.catalog
        if catalog is None:
            return None
        try:
            subject = await catalog.get_entity(scope, subject_id)
        except InvalidSchemaError:
            return None  # a malformed id is answered like an unknown one
        if not isinstance(subject, (Agent, AgentVersion, ModelDeployment)):
            return None
        if root(subject.domain_id) != domain:
            return None
        if isinstance(subject, ModelDeployment):
            kind = "model_card"
        elif isinstance(subject, (Agent, AgentVersion)):
            kind = "agent_card"
        else:
            return None

        version: AgentVersion | None = None
        agent: Agent | None = None
        if isinstance(subject, Agent):
            agent = subject
            current = (
                None if subject.current_version_id is None else root(subject.current_version_id)
            )
            found = None if current is None else await catalog.get_entity(scope, current)
            if isinstance(found, AgentVersion) and root(found.domain_id) == domain:
                version = found
        elif isinstance(subject, AgentVersion):
            version = subject
            parent = await catalog.get_entity(scope, root(subject.agent_id))
            if isinstance(parent, Agent) and root(parent.domain_id) == domain:
                agent = parent
        evaluated = version if version is not None else subject
        evaluated_id = root(evaluated.id)

        run = _Run(self._s, scope, domain, subject, agent, version, evaluated_id)
        values = await run.resolve(kind)

        specs = fields_for(kind)
        rows: list[dict[str, Any]] = []
        for spec in specs:
            if (
                kind == "agent_card"
                and spec.field_id == "current_version"
                and not isinstance(subject, Agent)
            ):
                continue
            rows.append(_row(spec, values.get(spec.field_id)))
        for extra_id, fact, source in run.truncations():
            rows.append(
                {
                    "field_id": extra_id,
                    "value": fact[0],
                    "source_kind": source,
                    "source_ref": fact[1],
                }
            )
        scope_note = SCOPE_LIMITED if run.scope_limited else None
        digest = _digest(kind, subject_id, rows, scope_note)
        card = SystemCard.model_validate(
            {
                "schema_version": SCHEMA_VERSION,
                "card_id": "card-" + hashlib.sha256(subject_id.encode("utf-8")).hexdigest()[:32],
                "card_kind": kind,
                "subject_id": subject_id,
                "generated_at": _ts(self._s.clock()),
                "fields": rows,
                "export_sha256": digest,
                "scope_note": scope_note,
            }
        )
        return BuiltCard(card, run.safety_records, run.safety_truncated, CARD_TEMPLATE_VERSION)


def _row(spec: FieldSpec, fact: Fact) -> dict[str, Any]:
    if fact is None:
        return {
            "field_id": spec.field_id,
            "value": None,
            "source_kind": "not_recorded",
            "source_ref": None,
        }
    return {
        "field_id": spec.field_id,
        "value": _clip(fact[0]),
        "source_kind": spec.source,
        "source_ref": fact[1],
    }


def _digest(kind: str, subject_id: str, rows: list[dict[str, Any]], scope_note: str | None) -> str:
    document = {
        "card_kind": kind,
        "subject_id": subject_id,
        "template_version": CARD_TEMPLATE_VERSION,
        "fields": rows,
        "scope_note": scope_note,
    }
    return hashlib.sha256(canonical_json(document).encode("utf-8")).hexdigest()


class _Run:
    """The reads of one card, with the caller's scope. Never shared between requests."""

    def __init__(
        self,
        sources: CardSources,
        scope: IdentityScope,
        domain: str,
        subject: Any,
        agent: Agent | None,
        version: AgentVersion | None,
        evaluated_id: str,
    ) -> None:
        self._s = sources
        self._scope = scope
        self._domain = domain
        self._subject = subject
        self._agent = agent
        self._version = version
        self._evaluated_id = evaluated_id
        self._now = sources.clock()
        self.scope_limited = False
        self.safety_records: tuple[SafetyEvaluationRecord, ...] = ()
        self.safety_truncated = False
        self._truncated: dict[str, str] = {}

    def _can(self, permission: Permission) -> bool:
        return self._s.permission_check(self._scope, permission, self._domain, self._now)

    def truncations(self) -> list[tuple[str, tuple[str, str], str]]:
        notes = {
            "catalog": ("truncated_catalog", "relations beyond the first 200 are not listed"),
            "evaluation": ("truncated_evaluation", "results beyond the newest 500 are not read"),
            "policy": ("truncated_policy", "violations beyond the first 200 are not counted"),
        }
        out: list[tuple[str, tuple[str, str], str]] = []
        for source in ("catalog", "evaluation", "policy"):
            if source in self._truncated:
                field_id, text = notes[source]
                out.append((field_id, (text, self._evaluated_id), source))
        return out

    # -- dispatch --------------------------------------------------------------------------

    async def resolve(self, kind: str) -> dict[str, Fact]:
        values: dict[str, Fact] = {}
        if kind == "agent_card":
            values.update(self._agent_facts())
            values.update(await self._agent_relations())
        else:
            values.update(self._model_facts())
            values.update(await self._model_relations())
        values.update(await self._risk_facts())
        values.update(await self._evaluation_facts())
        values.update(await self._safety_facts())
        values.update(await self._policy_facts())
        return values

    # -- catalog ---------------------------------------------------------------------------

    def _agent_facts(self) -> dict[str, Fact]:
        facts: dict[str, Fact] = {}
        agent, version, subject = self._agent, self._version, self._subject
        if agent is not None:
            agent_id = root(agent.id)
            facts["agent"] = (f"{root(agent.display_name)} ({agent_id})", agent_id)
            if agent.description is not None:
                facts["description"] = (root(agent.description), agent_id)
        if isinstance(subject, Agent) and version is not None:
            facts["current_version"] = (
                f"{root(version.id)} (resolved from the agent's current version)",
                root(subject.id),
            )
        if version is not None:
            vid = root(version.id)
            facts["version_label"] = (version.version_label, vid)
            if version.semver is not None:
                facts["semver"] = (str(root(version.semver)), vid)
            if version.released_at is not None:
                facts["released_at"] = (root(version.released_at), vid)
            facts["lifecycle_status"] = (str(root(version.lifecycle_status)), vid)
            if version.approval is not None:
                facts["approval"] = (_approval_text(version.approval), vid)
        return facts

    def _model_facts(self) -> dict[str, Fact]:
        model = self._subject
        mid = root(model.id)
        facts: dict[str, Fact] = {
            "deployment_name": (model.deployment_name, mid),
            "model_name": (model.model_name, mid),
            "provider": (str(root(model.provider)), mid),
            "lifecycle_status": (str(root(model.lifecycle_status)), mid),
        }
        optional: dict[str, Any] = {
            "model_version": model.model_version,
            "region": model.region,
            "sku": model.sku,
            "context_window_tokens": model.context_window_tokens,
            "max_output_tokens": model.max_output_tokens,
            "supports_tool_calling": model.supports_tool_calling,
        }
        for field_id, value in optional.items():
            if value is not None:
                text = (
                    str(root(value)).lower() if isinstance(root(value), bool) else str(root(value))
                )
                facts[field_id] = (text, mid)
        if model.modalities:
            facts["modalities"] = (", ".join(sorted(model.modalities)), mid)
        return facts

    async def _targets(
        self, node_id: str, direction: str, relations: list[str]
    ) -> list[tuple[str, str]]:
        """Visible ``(other end id, edge id)`` pairs of the presented, non-hidden edges.

        The other end is read WITH THE CALLER'S SCOPE; one the caller cannot see is dropped, so an
        edge never names an entity outside the scope. Bounded; ``catalog`` is marked truncated
        when the bound is hit."""
        catalog = self._s.catalog
        assert catalog is not None
        page = await catalog.list_edges_by_node(
            self._scope,
            node_id,
            direction,  # type: ignore[arg-type]
            EdgeFilter(relation_types=relations),  # type: ignore[arg-type]
            PageRequest(page_size=EDGE_BOUND),
        )
        if page.next_cursor is not None:
            self._truncated["catalog"] = "edges"
        overrides = await catalog.list_overrides_for_edges(self._scope, [e.id for e in page.items])
        found: dict[str, str] = {}
        for edge in sorted(page.items, key=lambda e: e.id):
            presented = rules.present_edge(edge, overrides.get(edge.id, ()), self._now)
            if presented.hidden:
                continue
            other = presented.target_id if presented.source_id == node_id else presented.source_id
            if other == node_id or other in found:
                continue
            if await catalog.get_entity(self._scope, other) is None:
                continue
            found[other] = presented.edge_id
        return sorted((other, edge_id) for other, edge_id in found.items())

    async def _owners(self, node_ids: Sequence[str]) -> Fact:
        seen: dict[str, str] = {}
        for node_id in node_ids:
            for other, edge_id in await self._targets(node_id, "out", ["owned_by"]):
                seen.setdefault(other, edge_id)
        if not seen:
            return None
        first = sorted(seen.values())[0]
        return (_listing(sorted(seen)), first)

    async def _agent_relations(self) -> dict[str, Fact]:
        facts: dict[str, Fact] = {}
        if self._s.catalog is None:
            return facts
        nodes = [
            n
            for n in (
                root(self._version.id) if self._version else None,
                root(self._agent.id) if self._agent else None,
            )
            if n
        ]
        owners = await self._owners(nodes)
        if owners is not None:
            facts["owner"] = owners
        if self._version is None:
            return facts
        vid = root(self._version.id)
        models = await self._targets(vid, "out", ["uses_model"])
        if models:
            facts["models"] = (_listing([m for m, _ in models]), models[0][1])
        invoked = [
            t for t in await self._targets(vid, "out", ["invokes"]) if _type_of(t[0]) == "tool"
        ]
        if invoked:
            facts["tools"] = (_listing([t for t, _ in invoked]), invoked[0][1])
        sources = await self._targets(vid, "out", ["reads", "grounded_by"])
        if sources:
            facts["data_sources"] = (_listing([s for s, _ in sources]), sources[0][1])
        return facts

    async def _model_relations(self) -> dict[str, Fact]:
        facts: dict[str, Fact] = {}
        if self._s.catalog is None:
            return facts
        mid = self._evaluated_id
        owners = await self._owners([mid])
        if owners is not None:
            facts["owner"] = owners
        users = await self._targets(mid, "in", ["uses_model"])
        if users:
            facts["used_by"] = (_listing([u for u, _ in users]), users[0][1])
        return facts

    # -- risk register ---------------------------------------------------------------------

    async def _risk_facts(self) -> dict[str, Fact]:
        risk = self._s.risk
        if risk is None:
            return {}
        if not self._s.permission_check(self._scope, Permission.RISK_READ, self._domain, self._now):
            self.scope_limited = True
            return {}
        systems = [
            s
            for s in await risk.systems_containing(self._evaluated_id, self._scope)
            if s.domain_id.root == self._domain and s.state != "retired"
        ]
        if not systems:
            return {}
        systems.sort(key=lambda s: s.ai_system_id.root)
        first = systems[0]
        system_id = first.ai_system_id.root
        ref = ai_system_canonical_id(self._scope.cloud, self._scope.customer_id, system_id)
        extra = "" if len(systems) == 1 else f"; {len(systems) - 1} further AI systems list it too"
        facts: dict[str, Fact] = {
            "intended_use": (
                f"{first.display_name.root} ({system_id}): {first.intended_use}{extra}",
                ref,
            )
        }
        determination = await risk.latest_determination(self._scope, self._domain, system_id)
        if determination is not None:
            facts["risk_tier"] = (
                describe_determination(determination),
                determination.determination_id.root,
            )
        assessment = await risk.latest_assessment(self._scope, self._domain, system_id)
        if assessment is not None:
            facts["impact_assessment"] = (
                describe_assessment(assessment),
                assessment.assessment_id.root,
            )
        return facts

    # -- evaluation results ----------------------------------------------------------------

    async def _evaluation_facts(self) -> dict[str, Fact]:
        store = self._s.evaluations
        if store is None:
            return {}
        windowed = await store.results_window(
            self._scope,
            self._domain,
            subject_id=self._evaluated_id,
            since=_EPOCH,
            limit=RESULT_BOUND,
        )
        if windowed.truncated:
            self._truncated["evaluation"] = "results"
        calibrations = {
            (c.judge_config_id, c.judge_config_version, c.dimension): c.state
            for c in await store.calibrations(self._scope, self._domain)
        }
        facts: dict[str, Fact] = {}
        for dimension in EVALUATION_DIMENSIONS:
            best: tuple[str, str, EvaluationResult, Any] | None = None
            for result in windowed.items:
                for score in result.scores:
                    if score.dimension != dimension:
                        continue
                    key = (result.completed_at.root, result.evaluation_id.root)
                    if best is None or key > (best[0], best[1]):
                        best = (key[0], key[1], result, score)
            if best is None:
                continue
            result, score = best[2], best[3]
            judge_key = judge_config_key(result.judge)
            state = (
                "not_applicable"
                if judge_key is None
                else calibrations.get((judge_key[0], judge_key[1], dimension), "uncalibrated")
            )
            facts[f"eval_{dimension}"] = (
                describe_score(result, score, state),
                f"evaluation:{result.evaluation_id.root}",
            )
        return facts

    # -- safety records --------------------------------------------------------------------

    async def _safety_facts(self) -> dict[str, Fact]:
        reader = self._s.safety
        if reader is None:
            return {}
        listed = await reader.list_for(
            self._scope, self._evaluated_id, limit=SAFETY_TABLE_LIMIT, domain_id=self._domain
        )
        self.safety_records = listed.items
        self.safety_truncated = listed.truncated
        if not listed.items:
            return {}
        latest = listed.items[0]
        return {"safety_evaluation": (describe_safety_record(latest), latest.record_id.root)}

    # -- policy violations -----------------------------------------------------------------

    async def _policy_facts(self) -> dict[str, Fact]:
        store = self._s.violations
        if store is None:
            return {}
        if not self._s.permission_check(
            self._scope, Permission.GOVPOLICY_READ, self._domain, self._now
        ):
            self.scope_limited = True
            return {}
        page = await store.list(
            self._scope.customer_id,
            ViolationFilters(
                domain_ids=(self._domain,), status="open", subject_id=self._evaluated_id
            ),
            PageRequest(page_size=VIOLATION_BOUND),
        )
        count = len(page.items)
        if page.next_cursor is not None:
            self._truncated["policy"] = "violations"
            text = f"{count} or more open violations"
        else:
            text = f"{count} open violations"
        return {"open_policy_violations": (text, self._evaluated_id)}


def _approval_text(approval: Any) -> str:
    parts = [f"state {root(approval.state)}"]
    for label, value in (
        ("requested", approval.requested_at),
        ("decided", approval.decided_at),
        ("decided by", approval.decided_by),
        ("policy", approval.policy_id),
        ("reason code", approval.reason_code),
    ):
        if value is not None:
            parts.append(f"{label} {root(value)}")
    return "; ".join(parts)
