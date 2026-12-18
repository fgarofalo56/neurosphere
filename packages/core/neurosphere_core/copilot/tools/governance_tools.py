"""The governance read tools and their registration (PRP-116 item 2).

Five bounded read tools over PRP-105's policy and violation stores, PRP-104's interaction metadata
and PRP-109's trail:

=========================  ================  =====================================================
tool                       permission        returns
=========================  ================  =====================================================
``list_policies``          ``govpolicy.read`` latest version of each policy (no author, no rules
                                             text beyond ids and kinds)
``list_violations``        ``govpolicy.read`` violation rows (ids, rule kind, subject, counts)
``explain_violation``      ``govpolicy.read`` one violation, its rule parameters, evidence refs and
                                             a FIXED server template per rule kind
``search_interactions``    ``data.read``      interaction METADATA rows (an allowlist)
``get_governance_trail``   ``audit.read``     the ten trail steps (status, time, audit ids, refs)
=========================  ================  =====================================================

Rules shared by every tool (the PRP-19 pattern): readable domains come from the server-derived
scope (``domains_with_permission``), never from arguments, and every record is filtered against
them again so a misbehaving port cannot leak another domain or cloud. Limits are clamped. An id
outside the caller's scope returns an empty result, exactly like a missing id. Nothing here reads
interaction content: the ports have no content method and the result rows are allowlists.

:func:`governance_specs` builds the read specs plus the two draft specs
(:mod:`.governance_drafts`); a tool whose port is not bound is not registered.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Final

from neurosphere_contracts.interactions.v1.interaction_record import InteractionRecord

from neurosphere_core.auth.scope import Permission
from neurosphere_core.copilot.tools.errors import ToolBudgetError
from neurosphere_core.copilot.tools.governance_drafts import draft_specs
from neurosphere_core.copilot.tools.governance_models import (
    INTERACTION_TOOL_FIELDS,
    MAX_INTERACTION_ROWS,
    MAX_INTERACTION_WINDOW_DAYS,
    EvidenceRefRow,
    FindingRow,
    InteractionPartRow,
    InteractionRow,
    ListPoliciesArgs,
    ListViolationsArgs,
    PolicyRow,
    SearchInteractionsArgs,
    SubjectRow,
    TrailRow,
    TrailStepRow,
    ViolationExplanationRow,
    ViolationRefArgs,
    ViolationRow,
    explanation_for,
)
from neurosphere_core.copilot.tools.governance_ports import (
    GovernanceToolContext,
    InteractionMetadataQuery,
    InteractionMetadataReader,
    PolicyReader,
    Row,
    TrailReader,
    ViolationReader,
    build_result,
    in_scope,
    locate_violation,
    readable_domains,
    text_of,
)
from neurosphere_core.copilot.tools.models import ToolResult
from neurosphere_core.copilot.tools.registry import ToolSpec
from neurosphere_core.governance.policy import StoredPolicy, StoredViolation, ViolationFilters
from neurosphere_core.paging import PageRequest
from neurosphere_core.scope import IdentityScope

__all__ = [
    "GOVERNANCE_DRAFT_TOOL_NAMES",
    "GOVERNANCE_READ_TOOL_NAMES",
    "GOVERNANCE_TOOL_NAMES",
    "GOVERNANCE_TOOL_PERMISSIONS",
    "MAX_GOVERNANCE_ROWS",
    "governance_specs",
]

#: Server ceiling for policy and violation rows per call.
MAX_GOVERNANCE_ROWS: Final = 100
_MAX_PAGES: Final = 5

GOVERNANCE_READ_TOOL_NAMES: Final = (
    "explain_violation",
    "get_governance_trail",
    "list_policies",
    "list_violations",
    "search_interactions",
)
GOVERNANCE_DRAFT_TOOL_NAMES: Final = ("draft_enforcement_mode_change", "request_policy_exception")
GOVERNANCE_TOOL_NAMES: Final = tuple(
    sorted((*GOVERNANCE_READ_TOOL_NAMES, *GOVERNANCE_DRAFT_TOOL_NAMES))
)
GOVERNANCE_TOOL_PERMISSIONS: Final = {
    "list_policies": Permission.GOVPOLICY_READ,
    "list_violations": Permission.GOVPOLICY_READ,
    "explain_violation": Permission.GOVPOLICY_READ,
    "search_interactions": Permission.DATA_READ,
    "get_governance_trail": Permission.AUDIT_READ,
    "request_policy_exception": Permission.ACTION_PROPOSE,
    "draft_enforcement_mode_change": Permission.ACTION_PROPOSE,
}

DESCRIPTIONS: Final = {
    "list_policies": (
        "List governance policies (latest version: id, status, mode, severity, rule ids and "
        "kinds) in the caller's readable domains."
    ),
    "list_violations": (
        "List governance policy violations (rule kind, subject, severity, status, counts) in "
        "the caller's readable domains."
    ),
    "explain_violation": (
        "Explain one policy violation by id: rule kind and parameters, subject, evidence "
        "references, first and last seen, occurrence count and exception status."
    ),
    "search_interactions": (
        "Search captured AI activity METADATA (agent, tool, data asset, detected category, at "
        "most 30 days, 50 rows): ids, times, redaction state, part sizes and finding counts. "
        "Never returns what was said."
    ),
    "get_governance_trail": (
        "The ten-step governance trail of one violation (status, time, audit ids and refs) and "
        "whether its audit chain verified."
    ),
    "request_policy_exception": (
        "Request (never approve) a time-boxed exception for one open violation. A reviewer "
        "decides it in the NeuroSphere review queue."
    ),
    "draft_enforcement_mode_change": (
        "Draft (never confirm or execute) a change of one enforcement binding's mode. A human "
        "confirms it in the NeuroSphere UI."
    ),
}


def _subject(violation: Any) -> SubjectRow:
    subject = violation.subject
    return SubjectRow(
        canonical_id=text_of(subject.canonical_id) or "",
        entity_type=text_of(subject.entity_type) or "",
    )


def _violation_row(stored: StoredViolation) -> ViolationRow:
    v = stored.violation
    return ViolationRow(
        violation_id=text_of(v.violation_id) or "",
        domain_id=text_of(v.domain_id) or "",
        policy_id=text_of(v.policy_id) or "",
        policy_version=v.policy_version,
        rule_id=text_of(v.rule_id) or "",
        rule_kind=text_of(v.rule_kind) or "",
        severity=text_of(v.severity) or "",
        status=v.status,
        subject=_subject(v),
        first_seen_at=text_of(v.first_seen_at) or "",
        last_seen_at=text_of(v.last_seen_at) or "",
        occurrence_count=v.occurrence_count,
        evidence_count=len(v.evidence),
        exception_id=text_of(v.exception_id),
    )


# -- list_policies -------------------------------------------------------------------------------


def _policy_row(stored: StoredPolicy) -> PolicyRow:
    p = stored.policy
    return PolicyRow(
        policy_id=text_of(p.policy_id) or "",
        policy_version=p.policy_version,
        domain_id=text_of(p.domain_id) or "",
        display_name=text_of(p.display_name) or "",
        status=p.status,
        mode=text_of(p.mode),
        severity=text_of(p.severity) or "",
        rule_ids=[text_of(r.rule_id) or "" for r in p.rules],
        rule_kinds=[text_of(r.kind) or "" for r in p.rules],
        published_at=text_of(p.published_at),
    )


def _list_policies(ctx: GovernanceToolContext, policies: PolicyReader) -> Any:
    async def run(scope: IdentityScope, args: ListPoliciesArgs) -> ToolResult:
        domains = readable_domains(scope, Permission.GOVPOLICY_READ, ctx.clock())
        limit = min(args.limit, MAX_GOVERNANCE_ROWS)
        truncated = args.limit > MAX_GOVERNANCE_ROWS
        rows: list[Row] = []
        cursor: str | None = None
        for _ in range(_MAX_PAGES):
            page = await policies.list(
                scope.customer_id, domains, PageRequest(page_size=limit, cursor=cursor)
            )
            for stored in page.items:
                p = stored.policy
                if not in_scope(scope, p.cloud, p.customer_id, p.domain_id):
                    continue
                if text_of(p.domain_id) not in domains:
                    continue
                if args.status is not None and p.status != args.status:
                    continue
                if args.policy_id is not None and text_of(p.policy_id) != args.policy_id:
                    continue
                row = _policy_row(stored)
                rows.append(
                    (
                        row.policy_id,
                        "governance_policy",
                        "governance_policy",
                        row.published_at or text_of(p.created_at),
                        row.model_dump(mode="json"),
                    )
                )
            cursor = page.next_cursor
            if cursor is None or len(rows) >= limit:
                break
        if len(rows) > limit or cursor is not None:
            truncated = True
        return build_result(ctx, "list_policies", rows[:limit], domains, truncated=truncated)

    return run


# -- list_violations -----------------------------------------------------------------------------


def _list_violations(ctx: GovernanceToolContext, violations: ViolationReader) -> Any:
    async def run(scope: IdentityScope, args: ListViolationsArgs) -> ToolResult:
        domains = readable_domains(scope, Permission.GOVPOLICY_READ, ctx.clock())
        limit = min(args.limit, MAX_GOVERNANCE_ROWS)
        truncated = args.limit > MAX_GOVERNANCE_ROWS
        filters = ViolationFilters(
            domain_ids=domains,
            status=args.status,
            policy_id=args.policy_id,
            severity=args.severity,
        )
        rows: list[Row] = []
        cursor: str | None = None
        for _ in range(_MAX_PAGES):
            page = await violations.list(
                scope.customer_id, filters, PageRequest(page_size=limit, cursor=cursor)
            )
            for stored in page.items:
                v = stored.violation
                if not in_scope(scope, v.cloud, v.customer_id, v.domain_id):
                    continue
                if text_of(v.domain_id) not in domains:
                    continue
                if args.status is not None and v.status != args.status:
                    continue
                if args.severity is not None and text_of(v.severity) != args.severity:
                    continue
                if args.policy_id is not None and text_of(v.policy_id) != args.policy_id:
                    continue
                if args.rule_kind is not None and text_of(v.rule_kind) != args.rule_kind:
                    continue
                row = _violation_row(stored)
                rows.append(
                    (
                        row.violation_id,
                        "policy_violation",
                        "governance_policy",
                        row.last_seen_at or None,
                        row.model_dump(mode="json"),
                    )
                )
            cursor = page.next_cursor
            if cursor is None or len(rows) >= limit:
                break
        if len(rows) > limit or cursor is not None:
            truncated = True
        return build_result(ctx, "list_violations", rows[:limit], domains, truncated=truncated)

    return run


# -- explain_violation ---------------------------------------------------------------------------


async def _rule_params(
    policies: PolicyReader | None, scope: IdentityScope, violation: Any
) -> dict[str, Any] | None:
    """The matched rule's declarative parameters, from the exact policy version (in scope)."""
    if policies is None:
        return None
    stored = await policies.get(
        scope.customer_id, text_of(violation.policy_id) or "", version=violation.policy_version
    )
    if stored is None:
        return None
    policy = stored.policy
    if not in_scope(scope, policy.cloud, policy.customer_id, policy.domain_id):
        return None
    if text_of(policy.domain_id) != text_of(violation.domain_id):
        return None
    for rule in policy.rules:
        if text_of(rule.rule_id) == text_of(violation.rule_id):
            dumped = rule.model_dump(mode="json")
            params = dumped.get("params")
            return dict(params) if isinstance(params, dict) else None  # pyright: ignore[reportUnknownArgumentType]
    return None


def _explain_violation(
    ctx: GovernanceToolContext, violations: ViolationReader, policies: PolicyReader | None
) -> Any:
    async def run(scope: IdentityScope, args: ViolationRefArgs) -> ToolResult:
        domains = readable_domains(scope, Permission.GOVPOLICY_READ, ctx.clock())
        stored = await locate_violation(violations, scope, domains, args.violation_id)
        if stored is None:  # missing and out of scope look the same: no record
            return build_result(ctx, "explain_violation", [], domains, truncated=False)
        v = stored.violation
        domain = text_of(v.domain_id) or ""
        exception_id = text_of(v.exception_id)
        if v.status == "excepted":
            exception_status = "excepted"
        elif exception_id is not None:
            exception_status = "exception_on_record"
        else:
            exception_status = "none"
        row = ViolationExplanationRow(
            violation_id=text_of(v.violation_id) or "",
            domain_id=domain,
            policy_id=text_of(v.policy_id) or "",
            policy_version=v.policy_version,
            rule_id=text_of(v.rule_id) or "",
            rule_kind=text_of(v.rule_kind) or "",
            rule_params=await _rule_params(policies, scope, v),
            severity=text_of(v.severity) or "",
            status=v.status,
            subject=_subject(v),
            evidence=[
                EvidenceRefRow(
                    evidence_kind=e.evidence_kind,
                    ref=e.ref,
                    observed_at=text_of(e.observed_at) or "",
                )
                for e in v.evidence
            ],
            first_seen_at=text_of(v.first_seen_at) or "",
            last_seen_at=text_of(v.last_seen_at) or "",
            occurrence_count=v.occurrence_count,
            exception_id=exception_id,
            exception_status=exception_status,
            explanation=explanation_for(text_of(v.rule_kind) or ""),
        )
        record: Row = (
            row.violation_id,
            "policy_violation",
            "governance_policy",
            row.last_seen_at or None,
            row.model_dump(mode="json"),
        )
        return build_result(ctx, "explain_violation", [record], [domain], truncated=False)

    return run


# -- search_interactions -------------------------------------------------------------------------


def _window(args: SearchInteractionsArgs, now: datetime) -> tuple[datetime, datetime]:
    until = args.until or now
    since = args.since or (until - timedelta(days=1))
    for moment in (since, until):
        if moment.tzinfo is None:
            raise ToolBudgetError("since and until must carry a time zone", reason="invalid_window")
    if since >= until:
        raise ToolBudgetError("since must be before until", reason="invalid_window")
    if until - since > timedelta(days=MAX_INTERACTION_WINDOW_DAYS):
        raise ToolBudgetError(
            f"the window is at most {MAX_INTERACTION_WINDOW_DAYS} days", reason="window_too_wide"
        )
    return since, until


def project_interaction(record: InteractionRecord) -> InteractionRow:
    """The allowlisted projection. Nothing outside ``INTERACTION_TOOL_FIELDS`` is read."""
    parts = text_of_list(record.parts)
    findings = list(record.findings_summary or [])
    sensitivity = record.sensitivity_categories
    return InteractionRow(
        interaction_id=text_of(record.interaction_id) or "",
        domain_id=text_of(record.domain_id) or "",
        occurred_at=text_of(record.occurred_at) or "",
        agent_id=text_of(record.agent_id),
        agent_version_id=text_of(record.agent_version_id),
        tool_id=text_of(record.tool_id),
        service_id=text_of(record.service_id),
        mcp_server_id=text_of(record.mcp_server_id),
        capture_source=record.capture_source,
        redaction_state=record.redaction_state,
        part_kinds=[
            InteractionPartRow(part=text_of(p.part) or "", char_count=p.char_count) for p in parts
        ],
        findings_summary=[
            FindingRow(category=text_of(f.category) or "", count=f.count, action=f.action)
            for f in findings
        ],
        sensitivity_categories=[
            text_of(c) or "" for c in (text_of_list(sensitivity) if sensitivity else [])
        ],
        data_asset_ids=[text_of(d) or "" for d in (record.data_asset_ids or [])],
        retention_class=record.retention_class,
        on_hold=bool(record.legal_hold_ids),
    )


def text_of_list(value: object) -> list[Any]:
    """A list held directly or inside a ``RootModel``."""
    inner: Any = getattr(value, "root", value)
    return list(inner) if isinstance(inner, (list, tuple)) else []  # pyright: ignore[reportUnknownArgumentType]


def _search_interactions(ctx: GovernanceToolContext, reader: InteractionMetadataReader) -> Any:
    async def run(scope: IdentityScope, args: SearchInteractionsArgs) -> ToolResult:
        now = ctx.clock()
        domains = readable_domains(scope, Permission.DATA_READ, now)
        since, until = _window(args, now)
        limit = min(args.limit, MAX_INTERACTION_ROWS)
        truncated = args.limit > MAX_INTERACTION_ROWS
        rows: list[Row] = []
        for domain in domains:
            if len(rows) >= limit:
                truncated = True
                break
            query = InteractionMetadataQuery(
                since=since,
                until=until,
                limit=limit - len(rows),
                agent_id=args.agent_id,
                tool_id=args.tool_id,
                data_asset_id=args.data_asset_id,
                detected_category=args.detected_category,
            )
            found = await reader.search(scope, domain, query)
            for record in found:
                if not in_scope(scope, record.cloud, record.customer_id, record.domain_id):
                    continue
                if text_of(record.domain_id) != domain:
                    continue
                row = project_interaction(record)
                data = row.model_dump(mode="json")
                if tuple(data) != INTERACTION_TOOL_FIELDS:  # pragma: no cover - pinned by a test
                    raise RuntimeError("interaction projection drifted from its allowlist")
                rows.append(
                    (
                        row.interaction_id,
                        "interaction_metadata",
                        "interactions",
                        row.occurred_at,
                        data,
                    )
                )
        if len(rows) > limit:
            rows, truncated = rows[:limit], True
        return build_result(ctx, "search_interactions", rows, domains, truncated=truncated)

    return run


# -- get_governance_trail ------------------------------------------------------------------------


def _get_governance_trail(
    ctx: GovernanceToolContext, violations: ViolationReader, trail: TrailReader
) -> Any:
    async def run(scope: IdentityScope, args: ViolationRefArgs) -> ToolResult:
        domains = readable_domains(scope, Permission.AUDIT_READ, ctx.clock())
        stored = await locate_violation(violations, scope, domains, args.violation_id)
        if stored is None:
            return build_result(ctx, "get_governance_trail", [], domains, truncated=False)
        domain = text_of(stored.violation.domain_id) or ""
        view = await trail.trail(scope, stored)
        row = TrailRow(
            violation_id=text_of(stored.violation.violation_id) or "",
            domain_id=domain,
            steps=[
                TrailStepRow(
                    step=s.step,
                    status=s.status,
                    at=s.at,
                    audit_ids=list(s.audit_ids),
                    refs=list(s.refs),
                )
                for s in view.steps
            ],
            complete=view.complete,
            chain_verified=view.chain_verified,
            truncated=view.truncated,
        )
        as_of = next((s.at for s in reversed(view.steps) if s.at is not None), None)
        record: Row = (
            row.violation_id,
            "governance_trail",
            "governance_trail",
            as_of,
            row.model_dump(mode="json"),
        )
        return build_result(
            ctx, "get_governance_trail", [record], [domain], truncated=view.truncated
        )

    return run


# -- registration --------------------------------------------------------------------------------


def governance_specs(ctx: GovernanceToolContext) -> list[ToolSpec]:
    """The governance specs whose ports are bound (sorted by name). Drafts need a drafter."""
    ports = ctx.ports
    specs: list[ToolSpec] = []

    def add(name: str, args_model: Any, handler: Any) -> None:
        specs.append(
            ToolSpec(
                name, DESCRIPTIONS[name], args_model, GOVERNANCE_TOOL_PERMISSIONS[name], handler
            )
        )

    if ports.policies is not None:
        add("list_policies", ListPoliciesArgs, _list_policies(ctx, ports.policies))
    if ports.violations is not None:
        add("list_violations", ListViolationsArgs, _list_violations(ctx, ports.violations))
        add(
            "explain_violation",
            ViolationRefArgs,
            _explain_violation(ctx, ports.violations, ports.policies),
        )
        if ports.trail is not None:
            add(
                "get_governance_trail",
                ViolationRefArgs,
                _get_governance_trail(ctx, ports.violations, ports.trail),
            )
    if ports.interactions is not None:
        add(
            "search_interactions",
            SearchInteractionsArgs,
            _search_interactions(ctx, ports.interactions),
        )
    for name, args_model, handler in draft_specs(ctx):
        add(name, args_model, handler)
    return sorted(specs, key=lambda s: s.name)
