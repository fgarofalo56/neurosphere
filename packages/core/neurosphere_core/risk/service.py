"""AI system register, recorded risk tiers and impact assessments (PRP-127 item 3).

Wording rule (owner decision GD-15): every record is the customer's own. The service stores who
recorded what, when and on which answers; it never computes, suggests or states a tier, and never
branches on a tier value. Renderings read "Recorded as <tier> by <person> on <date>".

Authorization is enforced on EVERY path, against the SERVER-DERIVED scope:

* each call re-checks ``risk.read`` / ``risk.manage`` on the path domain at execution time
  (core ``permits``, so an expired assignment is refused even if the API dependency ran first);
* member ids are resolved through an injected :data:`MemberLookup` that reads the catalog WITH
  THE CALLER'S SCOPE (never a system caller), so a steward cannot group agents they cannot see.
  A member outside the scope, in another domain, cloud or customer, of another entity type, or
  missing is the same 422 ``member_not_visible`` with the same body;
* a record id that does not exist in the path domain (including one of another domain or
  customer) is 404 and a ``not_found`` denial is appended to the domain's audit chain;
* an assessment version is edited and submitted only by its author; its HITL review is opened
  with the author as maker, so HITL refuses the author as reviewer (``self_approval_forbidden``).

Review read-back (:meth:`RiskRegisterService.sync_assessment_review`, clarification 6): run by the
read routes and by readers, written with the risk system actor and audited
``risk.assessment_review_applied``. It applies an outcome only when the HITL item is EXACTLY the
version's own review (deterministic item id, ``subject_ref`` of this version, the review action
kind, same customer and domain, the author as maker) and the effective decision belongs to that
item. An approval whose reviewer is the author is never honoured: the version is closed
``rejected`` with ``review_reason`` ``self_approval_refused``. A foreign or stale item changes
nothing. The write is ETag-conditional, so two concurrent read-backs apply the outcome once.

Audit detail is ids and reason codes only: answer notes, section narratives and intended-use text
are customer prose and never reach an audit record, log line or exception message.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, Literal, Protocol, cast

from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_contracts.risk.v1.ai_system import AiSystem
from neurosphere_contracts.risk.v1.impact_assessment import ImpactAssessment
from neurosphere_contracts.risk.v1.risk_tier import RiskTierDetermination
from pydantic import BaseModel, ValidationError

from neurosphere_core.audit import (
    AuditContext,
    AuditRepository,
    build_after,
    build_before,
    build_denied,
    domain_audit_chain_id,
    run_audited_mutation,
)
from neurosphere_core.audit.builders import Channel, DenialCode, make_subject
from neurosphere_core.audit.canonical import sha256_digest
from neurosphere_core.auth.scope.permissions import Permission, domains_with_permission, permits
from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    NotFoundError,
    StaleVersionError,
    ValidationIssue,
)
from neurosphere_core.hitl import HitlService, ImmutableDecision, ReviewItem
from neurosphere_core.risk.models import (
    AI_SYSTEM_ENTITY_TYPE,
    ASSESSMENT_NOT_EDITABLE,
    ASSESSMENT_NOT_FOUND,
    ASSESSMENT_REVIEW_ACTION_KIND,
    ASSESSMENT_REVIEW_EXISTS,
    DETERMINATION_ENTITY_TYPE,
    IMPACT_ASSESSMENT_ENTITY_TYPE,
    MEMBER_NOT_VISIBLE,
    MEMBER_TYPES,
    OPERATION_ASSESSMENT_DRAFT,
    OPERATION_ASSESSMENT_REVIEW_APPLIED,
    OPERATION_ASSESSMENT_SUBMIT,
    OPERATION_DETERMINATION_RECORD,
    OPERATION_SYSTEM_REGISTER,
    OPERATION_SYSTEM_RETIRE,
    OPERATION_SYSTEM_UPDATE,
    SCHEMA_VERSION,
    SYSTEM_NOT_FOUND,
    UNKNOWN_CONTROL_ID,
    StoredAssessment,
    StoredDetermination,
    StoredSystem,
    ai_system_canonical_id,
    assessment_canonical_id,
    assessment_version_ref,
    invalid,
    new_slug,
    review_item_id_for,
)
from neurosphere_core.risk.store import RiskStores
from neurosphere_core.risk.template_loader import TemplateSet, shipped_templates
from neurosphere_core.scope import IdentityScope

__all__ = [
    "ANSWERS_INCOMPLETE",
    "AUTHOR_ONLY",
    "DEFAULT_ASSESSMENT_TEMPLATE",
    "DEFAULT_QUESTIONNAIRE",
    "PERSON_REQUIRED",
    "RISK_PERMISSION_MISSING",
    "RISK_SYSTEM_ACTOR",
    "SELF_APPROVAL_REFUSED",
    "SYSTEM_RETIRED",
    "UNKNOWN_QUESTION",
    "UNKNOWN_QUESTIONNAIRE",
    "UNKNOWN_SECTION",
    "AssessmentSectionInput",
    "DeterminationInput",
    "MemberInfo",
    "MemberLookup",
    "PermissionCheck",
    "ReviewSyncResult",
    "RiskRegisterReader",
    "RiskRegisterService",
    "SystemInput",
    "default_permission_check",
]

DEFAULT_QUESTIONNAIRE: Final = "ai-use-v1"
DEFAULT_ASSESSMENT_TEMPLATE: Final = "impact-v1"

RISK_PERMISSION_MISSING: Final = "risk_permission_missing"
PERSON_REQUIRED: Final = "person_required"
SYSTEM_RETIRED: Final = "ai_system_retired"
SYSTEM_NOT_DRAFT: Final = "ai_system_not_draft"
SYSTEM_EXISTS: Final = "ai_system_exists"
UNKNOWN_QUESTIONNAIRE: Final = "unknown_questionnaire"
UNKNOWN_QUESTION: Final = "unknown_question"
ANSWERS_INCOMPLETE: Final = "answers_incomplete"
UNKNOWN_SECTION: Final = "unknown_section"
UNKNOWN_TEMPLATE: Final = "unknown_assessment_template"
AUTHOR_ONLY: Final = "assessment_author_only"
SELF_APPROVAL_REFUSED: Final = "self_approval_refused"
REVIEW_EXPIRED: Final = "review_expired"
INVALID_RECORD: Final = "invalid_risk_record"
MAX_REVIEW_REASON: Final = 1000

#: The register writes review outcomes as the platform, never as the reading user.
RISK_SYSTEM_ACTOR: Final = Actor(
    principal_pseudonym="svc.neurosphere-risk",
    principal_kind="service_principal",
    on_behalf_of=None,
)
RISK_SYSTEM_SCOPE_HASH: Final = sha256_digest({"system_scope": "neurosphere.risk"})

_PERSON: Final = re.compile(
    r"^(commercial|government):[a-z0-9._-]{1,128}:entra:person:p-[0-9a-f]{64}$"
)
_PRINCIPAL: Final = re.compile(
    r"^(commercial|government):[a-z0-9._-]{1,128}:entra:(person|principal):p-[0-9a-f]{64}$"
)
_log = logging.getLogger(__name__)

PermissionCheck = Callable[[IdentityScope, Permission, str, datetime], bool]
"""(server-derived scope, permission, domain id, now) -> allowed."""
Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class MemberInfo:
    entity_type: str
    domain_id: str


class MemberLookup(Protocol):
    """Read a catalog entity WITH the caller's scope; ``None`` when missing or not visible."""

    def __call__(self, scope: IdentityScope, entity_id: str) -> Awaitable[MemberInfo | None]: ...


ControlIds = Callable[[], frozenset[str]]
"""The control ids of the shipped control library (read only)."""


def default_permission_check(
    scope: IdentityScope, permission: Permission, domain_id: str, now: datetime
) -> bool:
    return permits(scope, permission, now=now, domain_id=domain_id)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _ts(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _principal_id(scope: IdentityScope) -> str:
    principal = scope.to_contract().principal.principal_id
    return str(getattr(principal, "root", principal))


def _reason(exc: BaseException) -> str:
    reason = getattr(exc, "reason", None) if isinstance(exc, NeuroSphereError) else None
    return reason if isinstance(reason, str) and reason else "error"


def _bare_etag(etag: str) -> str:
    value = etag.strip()
    if value.startswith("W/"):
        value = value[2:]
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def _etag_matches(current: str, given: str) -> bool:
    """``If-Match`` against the stored ETag, quoted or bare (the write then uses the STORED one)."""
    return bool(given) and _bare_etag(current) == _bare_etag(given)


def _require_etag(current: str, given: str) -> None:
    if not _etag_matches(current, given):
        raise StaleVersionError("the record changed", reason="risk_document_modified")


def _validated[M: BaseModel](model: type[M], data: dict[str, Any]) -> M:
    """Contract validation; issues name locations only, never the submitted value."""
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        issues = [
            ValidationIssue("/" + "/".join(str(p) for p in err["loc"]), err["type"])
            for err in exc.errors()[:20]
        ]
        error = InvalidSchemaError("the record does not match its contract", reason=INVALID_RECORD)
        error.errors = tuple(issues)
        raise error from None


def _member_not_visible() -> InvalidSchemaError:
    # One body for every cause (missing, out of scope, other domain/cloud/customer/type).
    return invalid(MEMBER_NOT_VISIBLE, "/member_ids", "a member id is not visible in this domain")


@dataclass(frozen=True, slots=True)
class SystemInput:
    ai_system_id: str
    display_name: str
    member_ids: Sequence[str]
    owner_ids: Sequence[str] = ()
    intended_use: str = ""


@dataclass(frozen=True, slots=True)
class DeterminationInput:
    tier: str
    answers: Sequence[dict[str, Any]]
    questionnaire_id: str = DEFAULT_QUESTIONNAIRE
    questionnaire_version: str = "1"
    framework: str | None = None


@dataclass(frozen=True, slots=True)
class AssessmentSectionInput:
    section_id: str
    narrative: str = ""
    control_ids: Sequence[str] = ()


@dataclass(slots=True)
class ReviewSyncResult:
    """What one read-back did (counts and codes only)."""

    outcome: Literal["unchanged", "approved", "rejected", "foreign", "self_approval_refused"]
    superseded: list[int] = field(default_factory=list)


class RiskRegisterService:
    """Register, determinations and assessments. See the module docstring for the rules."""

    def __init__(
        self,
        stores: RiskStores,
        audit: AuditRepository,
        hitl: HitlService | None,
        members: MemberLookup,
        control_ids: ControlIds,
        *,
        templates: TemplateSet | None = None,
        permission_check: PermissionCheck = default_permission_check,
        clock: Clock = _utc_now,
    ) -> None:
        self._stores = stores
        self._audit = audit
        self._hitl = hitl
        self._members = members
        self._control_ids = control_ids
        self._templates = templates or shipped_templates()
        self._check = permission_check
        self._clock = clock

    @property
    def stores(self) -> RiskStores:
        return self._stores

    @property
    def templates(self) -> TemplateSet:
        return self._templates

    # -- shared checks ---------------------------------------------------------------------

    def _ctx(
        self, scope: IdentityScope, correlation_id: str, operation: str, channel: Channel | None
    ) -> AuditContext:
        return AuditContext.from_scope(
            scope, correlation_id=correlation_id, operation=operation, channel=channel
        )

    async def _deny(
        self,
        scope: IdentityScope,
        domain_id: str,
        ctx: AuditContext,
        code: DenialCode,
        reason: str,
        canonical: str | None = None,
        entity_type: str = AI_SYSTEM_ENTITY_TYPE,
    ) -> None:
        subject = None if canonical is None else make_subject(canonical, entity_type)
        chain = domain_audit_chain_id(scope.customer_id, domain_id)
        await self._audit.append(
            chain, build_denied(ctx, code=code, reason=reason, subject=subject)
        )

    async def _authorize(
        self,
        scope: IdentityScope,
        domain_id: str,
        permission: Permission,
        ctx: AuditContext,
    ) -> None:
        """Execution-time check of ``permission`` on the domain (recorded denial on refusal)."""
        # ``permits`` reads role assignments, not ``allowed_domains``: an auditor holds
        # ``risk.read`` without data membership.
        if not self._check(scope, permission, domain_id, self._clock()):
            if domain_id.startswith(f"{scope.cloud}:{scope.customer_id}:"):
                try:
                    await self._deny(scope, domain_id, ctx, "forbidden", RISK_PERMISSION_MISSING)
                except InvalidSchemaError:
                    pass  # a domain id no chain can encode: the refusal still stands
            raise ForbiddenError(
                "the caller lacks the risk permission in this domain",
                reason=RISK_PERMISSION_MISSING,
            )

    async def _person(self, scope: IdentityScope, domain_id: str, ctx: AuditContext) -> str:
        person = _principal_id(scope)
        if not _PERSON.fullmatch(person):
            await self._deny(scope, domain_id, ctx, "invalid_schema", PERSON_REQUIRED)
            raise invalid(PERSON_REQUIRED, "/principal", "only a person can record this")
        return person

    async def _system(
        self, scope: IdentityScope, domain_id: str, ai_system_id: str, ctx: AuditContext
    ) -> StoredSystem:
        stored = await self._stores.systems.get(scope.customer_id, domain_id, ai_system_id)
        if stored is None:
            await self._deny(
                scope,
                domain_id,
                ctx,
                "not_found",
                SYSTEM_NOT_FOUND,
                ai_system_canonical_id(scope.cloud, scope.customer_id, ai_system_id),
            )
            raise NotFoundError("not found", reason=SYSTEM_NOT_FOUND)
        return stored

    async def _check_members(
        self, scope: IdentityScope, domain_id: str, member_ids: Sequence[str], ctx: AuditContext
    ) -> None:
        ids = list(member_ids)
        if not 1 <= len(ids) <= 64 or len(ids) != len(set(ids)):
            raise invalid(INVALID_RECORD, "/member_ids", "1 to 64 distinct member ids")
        for member in ids:
            parts = member.split(":") if isinstance(member, str) else []
            plausible = (
                len(parts) == 5
                and parts[0] == scope.cloud
                and parts[1] == scope.customer_id
                and parts[3] in MEMBER_TYPES
            )
            info = await self._members(scope, member) if plausible else None
            if info is None or info.domain_id != domain_id or info.entity_type not in MEMBER_TYPES:
                await self._deny(scope, domain_id, ctx, "invalid_schema", MEMBER_NOT_VISIBLE)
                raise _member_not_visible()

    async def _mutate[T](
        self,
        scope: IdentityScope,
        domain_id: str,
        ctx: AuditContext,
        subject_id: str,
        entity_type: str,
        state: dict[str, Any],
        detail: str,
        mutate: Callable[[], Awaitable[T]],
    ) -> T:
        subject = make_subject(subject_id, entity_type, state=state)
        return await run_audited_mutation(
            self._audit,
            domain_audit_chain_id(scope.customer_id, domain_id),
            before=build_before(ctx, subject),
            mutate=mutate,
            after=lambda _: build_after(
                ctx, subject, result="succeeded", verified=True, detail=detail
            ),
            on_error=lambda exc: build_after(
                ctx, subject, result="failed", verified=False, detail=_reason(exc)
            ),
        )

    # -- systems ---------------------------------------------------------------------------

    async def list_systems(
        self, scope: IdentityScope, domain_id: str, *, limit: int = 50, correlation_id: str
    ) -> list[StoredSystem]:
        ctx = self._ctx(scope, correlation_id, "risk.system_list", "rest")
        await self._authorize(scope, domain_id, Permission.RISK_READ, ctx)
        return await self._stores.systems.list(scope.customer_id, domain_id, limit=limit)

    async def get_system(
        self, scope: IdentityScope, domain_id: str, ai_system_id: str, *, correlation_id: str
    ) -> StoredSystem:
        ctx = self._ctx(scope, correlation_id, "risk.system_read", "rest")
        await self._authorize(scope, domain_id, Permission.RISK_READ, ctx)
        return await self._system(scope, domain_id, ai_system_id, ctx)

    async def create_system(
        self,
        scope: IdentityScope,
        domain_id: str,
        data: SystemInput,
        *,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> StoredSystem:
        ctx = self._ctx(scope, correlation_id, OPERATION_SYSTEM_REGISTER, channel)
        await self._authorize(scope, domain_id, Permission.RISK_MANAGE, ctx)
        await self._check_members(scope, domain_id, data.member_ids, ctx)
        now = _ts(self._clock())
        system = _validated(
            AiSystem,
            {
                "schema_version": SCHEMA_VERSION,
                "ai_system_id": data.ai_system_id,
                "version": 1,
                "cloud": scope.cloud,
                "customer_id": scope.customer_id,
                "domain_id": domain_id,
                "display_name": data.display_name,
                "member_ids": list(data.member_ids),
                "owner_ids": list(data.owner_ids),
                "intended_use": data.intended_use,
                "state": "draft",
                "current_determination_id": None,
                "created_at": now,
                "updated_at": now,
            },
        )

        async def mutate() -> StoredSystem:
            try:
                return await self._stores.systems.create(system)
            except StaleVersionError:
                raise StaleVersionError(
                    "an AI system with this id exists", reason=SYSTEM_EXISTS
                ) from None

        return await self._mutate(
            scope,
            domain_id,
            ctx,
            ai_system_canonical_id(scope.cloud, scope.customer_id, data.ai_system_id),
            AI_SYSTEM_ENTITY_TYPE,
            {"state": "draft", "version": 1, "members": len(data.member_ids)},
            "system_drafted",
            mutate,
        )

    async def update_system(
        self,
        scope: IdentityScope,
        domain_id: str,
        ai_system_id: str,
        data: SystemInput,
        *,
        if_match: str,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> StoredSystem:
        ctx = self._ctx(scope, correlation_id, OPERATION_SYSTEM_UPDATE, channel)
        await self._authorize(scope, domain_id, Permission.RISK_MANAGE, ctx)
        stored = await self._system(scope, domain_id, ai_system_id, ctx)
        _require_etag(stored.etag, if_match)
        current = stored.system
        if current.state == "retired":
            raise StaleVersionError("the AI system is retired", reason=SYSTEM_RETIRED)
        await self._check_members(scope, domain_id, data.member_ids, ctx)
        changed = _validated(
            AiSystem,
            {
                **current.model_dump(mode="json"),
                "version": current.version + 1,
                "display_name": data.display_name,
                "member_ids": list(data.member_ids),
                "owner_ids": list(data.owner_ids),
                "intended_use": data.intended_use,
                "updated_at": _ts(self._clock()),
            },
        )
        return await self._mutate(
            scope,
            domain_id,
            ctx,
            ai_system_canonical_id(scope.cloud, scope.customer_id, ai_system_id),
            AI_SYSTEM_ENTITY_TYPE,
            {"state": current.state, "version": changed.version, "members": len(data.member_ids)},
            "system_updated",
            lambda: self._stores.systems.replace(changed, if_match=stored.etag),
        )

    async def _transition(
        self,
        scope: IdentityScope,
        domain_id: str,
        ai_system_id: str,
        *,
        target: Literal["registered", "retired"],
        if_match: str,
        correlation_id: str,
        channel: Channel | None,
    ) -> StoredSystem:
        operation = OPERATION_SYSTEM_REGISTER if target == "registered" else OPERATION_SYSTEM_RETIRE
        ctx = self._ctx(scope, correlation_id, operation, channel)
        await self._authorize(scope, domain_id, Permission.RISK_MANAGE, ctx)
        stored = await self._system(scope, domain_id, ai_system_id, ctx)
        _require_etag(stored.etag, if_match)
        current = stored.system
        if target == "registered" and current.state != "draft":
            raise StaleVersionError(
                "only a draft system can be registered", reason=SYSTEM_NOT_DRAFT
            )
        if target == "retired" and current.state == "retired":
            raise StaleVersionError("the AI system is retired", reason=SYSTEM_RETIRED)
        changed = current.model_copy(
            update={
                "state": target,
                "version": current.version + 1,
                "updated_at": _validated(
                    AiSystem, {**current.model_dump(mode="json"), "updated_at": _ts(self._clock())}
                ).updated_at,
            }
        )
        # Retiring changes the register record only: the members' catalog lifecycle is untouched.
        return await self._mutate(
            scope,
            domain_id,
            ctx,
            ai_system_canonical_id(scope.cloud, scope.customer_id, ai_system_id),
            AI_SYSTEM_ENTITY_TYPE,
            {"state": target, "version": changed.version},
            f"system_{target}",
            lambda: self._stores.systems.replace(changed, if_match=stored.etag),
        )

    async def register_system(
        self,
        scope: IdentityScope,
        domain_id: str,
        ai_system_id: str,
        *,
        if_match: str,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> StoredSystem:
        return await self._transition(
            scope,
            domain_id,
            ai_system_id,
            target="registered",
            if_match=if_match,
            correlation_id=correlation_id,
            channel=channel,
        )

    async def retire_system(
        self,
        scope: IdentityScope,
        domain_id: str,
        ai_system_id: str,
        *,
        if_match: str,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> StoredSystem:
        return await self._transition(
            scope,
            domain_id,
            ai_system_id,
            target="retired",
            if_match=if_match,
            correlation_id=correlation_id,
            channel=channel,
        )

    # -- determinations --------------------------------------------------------------------

    async def list_determinations(
        self,
        scope: IdentityScope,
        domain_id: str,
        ai_system_id: str,
        *,
        limit: int = 50,
        correlation_id: str,
    ) -> list[StoredDetermination]:
        ctx = self._ctx(scope, correlation_id, "risk.determination_list", "rest")
        await self._authorize(scope, domain_id, Permission.RISK_READ, ctx)
        await self._system(scope, domain_id, ai_system_id, ctx)
        return await self._stores.determinations.list_for_system(
            scope.customer_id, domain_id, ai_system_id, limit=limit
        )

    def _check_answers(self, data: DeterminationInput) -> str:
        template = self._templates.questionnaire(data.questionnaire_id)
        if template is None or template.version != data.questionnaire_version:
            raise invalid(UNKNOWN_QUESTIONNAIRE, "/questionnaire_id", "unknown questionnaire")
        ids = [str(a.get("question_id")) for a in data.answers]
        if len(ids) != len(set(ids)) or not set(ids) <= template.question_ids:
            raise invalid(UNKNOWN_QUESTION, "/answers", "an answer names an unknown question")
        if not template.required_ids <= set(ids):
            raise invalid(
                ANSWERS_INCOMPLETE,
                "/answers",
                "every required question needs an answer (unknown is allowed)",
            )
        return data.framework or template.framework

    async def record_determination(
        self,
        scope: IdentityScope,
        domain_id: str,
        ai_system_id: str,
        data: DeterminationInput,
        *,
        if_match: str,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> tuple[StoredDetermination, StoredSystem]:
        """Append a determination and make it current (``If-Match`` is the SYSTEM's ETag)."""
        ctx = self._ctx(scope, correlation_id, OPERATION_DETERMINATION_RECORD, channel)
        await self._authorize(scope, domain_id, Permission.RISK_MANAGE, ctx)
        stored = await self._system(scope, domain_id, ai_system_id, ctx)
        if stored.system.state == "retired":
            raise StaleVersionError("the AI system is retired", reason=SYSTEM_RETIRED)
        framework = self._check_answers(data)
        person = await self._person(scope, domain_id, ctx)
        determination = _validated(
            RiskTierDetermination,
            {
                "schema_version": SCHEMA_VERSION,
                "determination_id": new_slug("rd"),
                "ai_system_id": ai_system_id,
                "framework": framework,
                "tier": data.tier,
                "questionnaire_id": data.questionnaire_id,
                "questionnaire_version": data.questionnaire_version,
                "answers": [dict(a) for a in data.answers],
                "determined_by": person,  # derived from the caller, never from the body
                "determined_at": _ts(self._clock()),
                "review_item_id": None,
                "cloud": scope.cloud,
                "customer_id": scope.customer_id,
                "domain_id": domain_id,
            },
        )
        system = stored.system
        current = system.model_copy(
            update={
                "current_determination_id": determination.determination_id.root,
                "version": system.version + 1,
                "updated_at": determination.determined_at,
            }
        )

        async def mutate() -> tuple[StoredDetermination, StoredSystem]:
            if not _etag_matches(stored.etag, if_match):
                raise StaleVersionError("the AI system changed", reason="risk_document_modified")
            made = await self._stores.determinations.create(determination)
            updated = await self._stores.systems.replace(current, if_match=stored.etag)
            return made, updated

        return await self._mutate(
            scope,
            domain_id,
            ctx,
            ai_system_canonical_id(scope.cloud, scope.customer_id, ai_system_id),
            DETERMINATION_ENTITY_TYPE,
            {
                "determination_id": determination.determination_id.root,
                "tier": determination.tier,
                "framework": determination.framework,
                "answers_sha256": sha256_digest(
                    [a.model_dump(mode="json") for a in determination.answers]
                ),
            },
            "determination_recorded",
            mutate,
        )

    # -- assessments -----------------------------------------------------------------------

    def _sections(
        self, template_id: str, sections: Sequence[AssessmentSectionInput]
    ) -> list[dict[str, Any]]:
        template = self._templates.assessment(template_id)
        if template is None:
            raise invalid(UNKNOWN_TEMPLATE, "/template_id", "unknown assessment template")
        given: dict[str, AssessmentSectionInput] = {}
        for section in sections:
            if section.section_id not in template.section_ids or section.section_id in given:
                raise invalid(UNKNOWN_SECTION, "/sections", "an unknown or repeated section id")
            given[section.section_id] = section
        known = self._control_ids()
        out: list[dict[str, Any]] = []
        for entry in template.sections:
            section = given.get(entry.section_id, AssessmentSectionInput(entry.section_id))
            controls = list(section.control_ids)
            if any(c not in known for c in controls):
                raise invalid(UNKNOWN_CONTROL_ID, "/sections/control_ids", "an unknown control id")
            out.append(
                {
                    "section_id": entry.section_id,
                    "title": entry.title,
                    "narrative": section.narrative,
                    "control_ids": controls,
                }
            )
        return out

    async def _versions(
        self, scope: IdentityScope, domain_id: str, assessment_id: str
    ) -> list[StoredAssessment]:
        return await self._stores.assessments.list(
            scope.customer_id, domain_id, assessment_id=assessment_id, limit=200
        )

    async def _latest(
        self, scope: IdentityScope, domain_id: str, assessment_id: str, ctx: AuditContext
    ) -> StoredAssessment:
        versions = await self._versions(scope, domain_id, assessment_id)
        if not versions:
            await self._deny_assessment(scope, domain_id, ctx, assessment_id)
            raise NotFoundError("not found", reason=ASSESSMENT_NOT_FOUND)
        return max(versions, key=lambda s: s.assessment.version)

    async def _deny_assessment(
        self, scope: IdentityScope, domain_id: str, ctx: AuditContext, assessment_id: str
    ) -> None:
        await self._deny(
            scope,
            domain_id,
            ctx,
            "not_found",
            ASSESSMENT_NOT_FOUND,
            assessment_canonical_id(scope.cloud, scope.customer_id, assessment_id),
            IMPACT_ASSESSMENT_ENTITY_TYPE,
        )

    async def require_assessment_of(
        self,
        scope: IdentityScope,
        domain_id: str,
        ai_system_id: str,
        assessment_id: str,
        *,
        correlation_id: str,
    ) -> None:
        """404 with a recorded denial unless ``assessment_id`` belongs to the path's system."""
        ctx = self._ctx(scope, correlation_id, "risk.assessment_read", "rest")
        versions = await self._versions(scope, domain_id, assessment_id)
        if not versions or versions[0].assessment.ai_system_id.root != ai_system_id:
            await self._deny_assessment(scope, domain_id, ctx, assessment_id)
            raise NotFoundError("not found", reason=ASSESSMENT_NOT_FOUND)

    async def list_assessments(
        self,
        scope: IdentityScope,
        domain_id: str,
        ai_system_id: str,
        *,
        correlation_id: str,
        limit: int = 100,
    ) -> list[StoredAssessment]:
        """Every version of the system's assessments, newest version first per assessment.

        In-review versions are read back first (clarification 6)."""
        ctx = self._ctx(scope, correlation_id, "risk.assessment_list", "rest")
        await self._authorize(scope, domain_id, Permission.RISK_READ, ctx)
        await self._system(scope, domain_id, ai_system_id, ctx)
        found = await self._stores.assessments.list(
            scope.customer_id, domain_id, ai_system_id=ai_system_id, limit=limit
        )
        if any(s.assessment.status == "in_review" for s in found):
            for stored in found:
                if stored.assessment.status == "in_review":
                    await self.sync_assessment_review(stored, correlation_id=correlation_id)
            found = await self._stores.assessments.list(
                scope.customer_id, domain_id, ai_system_id=ai_system_id, limit=limit
            )
        return found

    async def get_assessment_version(
        self,
        scope: IdentityScope,
        domain_id: str,
        assessment_id: str,
        version: int,
        *,
        correlation_id: str,
    ) -> StoredAssessment:
        ctx = self._ctx(scope, correlation_id, "risk.assessment_read", "rest")
        await self._authorize(scope, domain_id, Permission.RISK_READ, ctx)
        stored = await self._stores.assessments.get(
            scope.customer_id, domain_id, assessment_id, version
        )
        if stored is None:
            await self._deny_assessment(scope, domain_id, ctx, assessment_id)
            raise NotFoundError("not found", reason=ASSESSMENT_NOT_FOUND)
        if stored.assessment.status == "in_review":
            await self.sync_assessment_review(stored, correlation_id=correlation_id)
            refreshed = await self._stores.assessments.get(
                scope.customer_id, domain_id, assessment_id, version
            )
            stored = refreshed or stored
        return stored

    async def create_assessment(
        self,
        scope: IdentityScope,
        domain_id: str,
        ai_system_id: str,
        sections: Sequence[AssessmentSectionInput],
        *,
        template_id: str = DEFAULT_ASSESSMENT_TEMPLATE,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> StoredAssessment:
        ctx = self._ctx(scope, correlation_id, OPERATION_ASSESSMENT_DRAFT, channel)
        await self._authorize(scope, domain_id, Permission.RISK_MANAGE, ctx)
        stored = await self._system(scope, domain_id, ai_system_id, ctx)
        if stored.system.state == "retired":
            raise StaleVersionError("the AI system is retired", reason=SYSTEM_RETIRED)
        body = self._sections(template_id, sections)
        author = await self._person(scope, domain_id, ctx)
        now = _ts(self._clock())
        assessment = _validated(
            ImpactAssessment,
            {
                "schema_version": SCHEMA_VERSION,
                "assessment_id": new_slug("ia"),
                "ai_system_id": ai_system_id,
                "version": 1,
                "status": "draft",
                "template_id": template_id,
                "sections": body,
                "review_item_id": None,
                "approved_at": None,
                "audit_id": None,
                "cloud": scope.cloud,
                "customer_id": scope.customer_id,
                "domain_id": domain_id,
                "authored_by": author,
                "created_at": now,
                "updated_at": now,
            },
        )
        return await self._mutate(
            scope,
            domain_id,
            ctx,
            assessment_canonical_id(scope.cloud, scope.customer_id, assessment.assessment_id.root),
            IMPACT_ASSESSMENT_ENTITY_TYPE,
            {"version": 1, "status": "draft", "sections_sha256": sha256_digest(body)},
            "assessment_drafted",
            lambda: self._stores.assessments.create(assessment),
        )

    async def save_draft(
        self,
        scope: IdentityScope,
        domain_id: str,
        assessment_id: str,
        version: int,
        sections: Sequence[AssessmentSectionInput],
        *,
        if_match: str,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> StoredAssessment:
        """Edit the draft version ``version``, or open version N+1 after an approved or rejected
        version N (``If-Match`` is version N's ETag). Anything else is not editable."""
        ctx = self._ctx(scope, correlation_id, OPERATION_ASSESSMENT_DRAFT, channel)
        await self._authorize(scope, domain_id, Permission.RISK_MANAGE, ctx)
        latest = await self._latest(scope, domain_id, assessment_id, ctx)
        if latest.assessment.status == "in_review":
            await self.sync_assessment_review(latest, correlation_id=correlation_id)
            latest = await self._latest(scope, domain_id, assessment_id, ctx)
        current = latest.assessment
        person = await self._person(scope, domain_id, ctx)
        body = self._sections(current.template_id.root, sections)
        now = _ts(self._clock())
        canonical = assessment_canonical_id(scope.cloud, scope.customer_id, assessment_id)
        if version == current.version and current.status == "draft":
            _require_etag(latest.etag, if_match)
            if current.authored_by.root != person:
                await self._deny(scope, domain_id, ctx, "forbidden", AUTHOR_ONLY, canonical)
                raise ForbiddenError("only the author edits a draft", reason=AUTHOR_ONLY)
            # A submit whose document write was lost leaves the version ``draft`` with its review
            # item already open (or decided): the text under a review item never changes.
            if self._hitl is not None and (
                await self._hitl.get(
                    review_item_id_for(scope.customer_id, domain_id, assessment_id, version)
                )
                is not None
            ):
                raise StaleVersionError(
                    "this version is already under review", reason=ASSESSMENT_REVIEW_EXISTS
                )
            changed = _validated(
                ImpactAssessment,
                {**current.model_dump(mode="json"), "sections": body, "updated_at": now},
            )
            return await self._mutate(
                scope,
                domain_id,
                ctx,
                canonical,
                IMPACT_ASSESSMENT_ENTITY_TYPE,
                {"version": version, "status": "draft", "sections_sha256": sha256_digest(body)},
                "assessment_draft_saved",
                lambda: self._stores.assessments.replace(changed, if_match=latest.etag),
            )
        if version == current.version + 1 and current.status in ("approved", "rejected"):
            if not _etag_matches(latest.etag, if_match):
                raise StaleVersionError("the assessment changed", reason="risk_document_modified")
            following = _validated(
                ImpactAssessment,
                {
                    **current.model_dump(mode="json"),
                    "version": version,
                    "status": "draft",
                    "sections": body,
                    "review_item_id": None,
                    "approved_at": None,
                    "audit_id": None,
                    "authored_by": person,
                    "created_at": now,
                    "updated_at": now,
                },
            )
            return await self._mutate(
                scope,
                domain_id,
                ctx,
                canonical,
                IMPACT_ASSESSMENT_ENTITY_TYPE,
                {"version": version, "status": "draft", "sections_sha256": sha256_digest(body)},
                "assessment_version_opened",
                lambda: self._stores.assessments.create(following),
            )
        raise StaleVersionError("this version cannot be edited", reason=ASSESSMENT_NOT_EDITABLE)

    async def submit(
        self,
        scope: IdentityScope,
        domain_id: str,
        assessment_id: str,
        version: int,
        *,
        if_match: str,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> tuple[StoredAssessment, ReviewItem]:
        """``draft -> in_review`` and one HITL review (kind ``recommendation``, action kind
        ``impact_assessment_review``) with the author as maker."""
        if self._hitl is None:
            raise StaleVersionError("review is not configured", reason="hitl_unconfigured")
        hitl = self._hitl
        ctx = self._ctx(scope, correlation_id, OPERATION_ASSESSMENT_SUBMIT, channel)
        await self._authorize(scope, domain_id, Permission.RISK_MANAGE, ctx)
        stored = await self._stores.assessments.get(
            scope.customer_id, domain_id, assessment_id, version
        )
        if stored is None:
            await self._deny_assessment(scope, domain_id, ctx, assessment_id)
            raise NotFoundError("not found", reason=ASSESSMENT_NOT_FOUND)
        current = stored.assessment
        canonical = assessment_canonical_id(scope.cloud, scope.customer_id, assessment_id)
        person = await self._person(scope, domain_id, ctx)
        if current.authored_by.root != person:
            await self._deny(scope, domain_id, ctx, "forbidden", AUTHOR_ONLY, canonical)
            raise ForbiddenError("only the author submits a version", reason=AUTHOR_ONLY)
        if current.status != "draft":
            raise StaleVersionError("only a draft can be submitted", reason=ASSESSMENT_NOT_EDITABLE)
        if not _etag_matches(stored.etag, if_match):
            raise StaleVersionError("the assessment changed", reason="risk_document_modified")
        item_id = review_item_id_for(scope.customer_id, domain_id, assessment_id, version)
        subject_ref = assessment_version_ref(scope.cloud, scope.customer_id, assessment_id, version)
        now = self._clock()
        in_review = _validated(
            ImpactAssessment,
            {
                **current.model_dump(mode="json"),
                "status": "in_review",
                "review_item_id": item_id,
                "updated_at": _ts(now),
            },
        )

        async def mutate() -> tuple[StoredAssessment, ReviewItem]:
            try:
                item = await hitl.open_item(
                    kind="recommendation",
                    action_kind=ASSESSMENT_REVIEW_ACTION_KIND,
                    customer_id=scope.customer_id,
                    domain_id=domain_id,
                    subject_ref=subject_ref,
                    now=now,
                    correlation_id=correlation_id,
                    item_id=item_id,
                    maker_principal_id=person,
                    maker=ctx.actor,
                    opened_by=ctx.actor,
                    scope_hash=scope.scope_hash,
                    channel=channel,
                )
            except StaleVersionError as exc:
                if exc.reason != "review_item_exists":
                    raise
                # A retry after a lost write: reuse the item only when it is this version's own
                # and still undecided. A decided item never seals a resubmitted version.
                existing = await hitl.get(item_id)
                if existing is None or not _own_item(existing, in_review):
                    raise
                if existing.is_final or existing.decision_id is not None:
                    raise StaleVersionError(
                        "this version's review was already decided",
                        reason=ASSESSMENT_REVIEW_EXISTS,
                    ) from exc
                item = existing
            made = await self._stores.assessments.replace(in_review, if_match=stored.etag)
            return made, item

        return await self._mutate(
            scope,
            domain_id,
            ctx,
            canonical,
            IMPACT_ASSESSMENT_ENTITY_TYPE,
            {"version": version, "status": "in_review", "review_item_id": item_id},
            "assessment_submitted",
            mutate,
        )

    # -- review read-back ------------------------------------------------------------------

    async def sync_assessment_review(
        self, stored: StoredAssessment, *, correlation_id: str
    ) -> ReviewSyncResult:
        """Apply the version's own HITL outcome (see the module docstring). Idempotent."""
        assessment = stored.assessment
        if assessment.status != "in_review" or assessment.review_item_id is None:
            return ReviewSyncResult("unchanged")
        if self._hitl is None:
            return ReviewSyncResult("unchanged")
        item = await self._hitl.get(assessment.review_item_id)
        if item is None:
            return ReviewSyncResult("unchanged")
        if not _own_item(item, assessment):
            _log.warning(
                "risk_review_foreign assessment_id=%s version=%s",
                assessment.assessment_id.root,
                assessment.version,
            )
            return ReviewSyncResult("foreign")
        state = item.state_name
        ctx = AuditContext.model_validate(
            {
                "actor": RISK_SYSTEM_ACTOR.model_dump(mode="json"),
                "scope_hash": RISK_SYSTEM_SCOPE_HASH,
                "correlation_id": correlation_id,
                "operation": OPERATION_ASSESSMENT_REVIEW_APPLIED,
                "channel": "worker",
                "intent_id": None,
            }
        )
        if state == "expired":
            await self._close(ctx, stored, "rejected", REVIEW_EXPIRED, None, None)
            return ReviewSyncResult("rejected")
        if state not in ("approved", "rejected"):
            return ReviewSyncResult("unchanged")
        decision = await self._decision(item)
        if decision is None:
            return ReviewSyncResult("unchanged")
        reviewer = _reviewer_id(item, decision)
        if reviewer is None:
            return ReviewSyncResult("unchanged")  # a reviewer that cannot be named: wait
        if state == "approved" and reviewer == assessment.authored_by.root:
            await self._close(
                ctx, stored, "rejected", SELF_APPROVAL_REFUSED, reviewer, SELF_APPROVAL_REFUSED
            )
            return ReviewSyncResult("self_approval_refused")
        if state == "rejected":
            reason = decision.reason[:MAX_REVIEW_REASON] if decision.reason else None
            await self._close(ctx, stored, "rejected", reason, reviewer, "assessment_rejected")
            return ReviewSyncResult("rejected")
        decided_at = item.decided_at or self._clock()
        superseded = await self._approve(ctx, stored, reviewer, decided_at)
        return ReviewSyncResult("approved", superseded)

    async def _decision(self, item: ReviewItem) -> ImmutableDecision | None:
        if item.decision_id is None or self._hitl is None:
            return None
        for decision in await self._hitl.decisions(item.item_id):
            if (
                str(decision.decision_id.root) == item.decision_id
                and str(decision.review_item_id.root) == item.item_id
            ):
                return decision
        return None

    async def _close(
        self,
        ctx: AuditContext,
        stored: StoredAssessment,
        status: Literal["rejected"],
        review_reason: str | None,
        decided_by: str | None,
        detail: str | None,
    ) -> None:
        current = stored.assessment
        changed = current.model_copy(
            update={
                "status": status,
                "updated_at": _validated(
                    ImpactAssessment,
                    {**current.model_dump(mode="json"), "updated_at": _ts(self._clock())},
                ).updated_at,
            }
        )
        await self._apply(
            ctx,
            stored,
            changed,
            detail or REVIEW_EXPIRED,
            review_reason=review_reason,
            decided_by=decided_by,
        )

    async def _approve(
        self, ctx: AuditContext, stored: StoredAssessment, reviewer: str, decided_at: datetime
    ) -> list[int]:
        current = stored.assessment
        chain = domain_audit_chain_id(current.customer_id.root, current.domain_id.root)
        subject = self._subject(current, "approved")
        before = await self._audit.append(chain, build_before(ctx, subject))
        approved = _validated(
            ImpactAssessment,
            {
                **current.model_dump(mode="json"),
                "status": "approved",
                "approved_at": _ts(decided_at),
                "audit_id": str(before.audit_id.root),
                "updated_at": _ts(self._clock()),
            },
        )
        try:
            await self._stores.assessments.replace(
                approved, if_match=stored.etag, decided_by=reviewer
            )
        except Exception as exc:
            await self._audit.append(
                chain,
                build_after(ctx, subject, result="failed", verified=False, detail=_reason(exc)),
            )
            if isinstance(exc, StaleVersionError):
                return []  # another read-back applied it first
            raise
        await self._audit.append(
            chain,
            build_after(
                ctx, subject, result="succeeded", verified=True, detail="assessment_approved"
            ),
        )
        superseded: list[int] = []
        for other in await self._stores.assessments.list(
            current.customer_id.root,
            current.domain_id.root,
            assessment_id=current.assessment_id.root,
            status="approved",
            limit=200,
        ):
            if other.assessment.version >= current.version:
                continue
            older = other.assessment.model_copy(update={"status": "superseded"})
            await self._apply(ctx, other, older, "assessment_superseded")
            superseded.append(other.assessment.version)
        return superseded

    async def _apply(
        self,
        ctx: AuditContext,
        stored: StoredAssessment,
        changed: ImpactAssessment,
        detail: str,
        *,
        review_reason: str | None = None,
        decided_by: str | None = None,
    ) -> None:
        chain = domain_audit_chain_id(changed.customer_id.root, changed.domain_id.root)
        subject = self._subject(changed, changed.status)

        async def mutate() -> StoredAssessment:
            return await self._stores.assessments.replace(
                changed, if_match=stored.etag, review_reason=review_reason, decided_by=decided_by
            )

        try:
            await run_audited_mutation(
                self._audit,
                chain,
                before=build_before(ctx, subject),
                mutate=mutate,
                after=lambda _: build_after(
                    ctx, subject, result="succeeded", verified=True, detail=detail
                ),
                on_error=lambda exc: build_after(
                    ctx, subject, result="failed", verified=False, detail=_reason(exc)
                ),
            )
        except StaleVersionError:
            return  # a concurrent read-back won; the outcome is applied once

    @staticmethod
    def _subject(assessment: ImpactAssessment, status: str) -> Any:
        return make_subject(
            assessment_canonical_id(
                assessment.cloud.root, assessment.customer_id.root, assessment.assessment_id.root
            ),
            IMPACT_ASSESSMENT_ENTITY_TYPE,
            state={
                "version": assessment.version,
                "status": status,
                "review_item_id": assessment.review_item_id,
            },
        )


def _own_item(item: ReviewItem, assessment: ImpactAssessment) -> bool:
    """True only for the version's OWN review: anything else may never seal it."""
    customer = assessment.customer_id.root
    domain = assessment.domain_id.root
    aid = assessment.assessment_id.root
    expected_id = review_item_id_for(customer, domain, aid, assessment.version)
    maker = item.maker_principal_id
    return (
        item.item_id == expected_id
        and assessment.review_item_id == expected_id
        and item.kind == "recommendation"
        and item.action_kind == ASSESSMENT_REVIEW_ACTION_KIND
        and item.customer_id == customer
        and item.domain_id == domain
        and item.subject_ref
        == assessment_version_ref(assessment.cloud.root, customer, aid, assessment.version)
        and str(getattr(maker, "root", maker)) == assessment.authored_by.root
    )


def _reviewer_id(item: ReviewItem, decision: ImmutableDecision) -> str | None:
    reviewer = decision.reviewer
    kind = "person" if reviewer.principal_kind == "user" else "principal"
    candidate = ":".join(
        (item.cloud, item.customer_id, "entra", kind, reviewer.principal_pseudonym)
    )
    return candidate if _PRINCIPAL.fullmatch(candidate) else None


class RiskRegisterReader:
    """Read-only view for PRP-129 (CI gate) and PRP-131 (cards). Scope-filtered."""

    def __init__(
        self,
        stores: RiskStores,
        *,
        permission_check: PermissionCheck = default_permission_check,
        clock: Clock = _utc_now,
    ) -> None:
        self._stores = stores
        self._check = permission_check
        self._clock = clock

    def _readable(self, scope: IdentityScope) -> list[str]:
        now = self._clock()
        prefix = f"{scope.cloud}:{scope.customer_id}:"
        candidates = domains_with_permission(scope, Permission.RISK_READ, now=now)
        return sorted(
            d
            for d in candidates
            if d.startswith(prefix) and self._check(scope, Permission.RISK_READ, d, now)
        )

    async def systems_containing(self, entity_id: str, scope: IdentityScope) -> list[AiSystem]:
        found: list[AiSystem] = []
        for domain in self._readable(scope):
            for stored in await self._stores.systems.list(
                scope.customer_id, domain, containing=entity_id, limit=200
            ):
                found.append(stored.system)
        return found

    async def latest_determination(
        self, scope: IdentityScope, domain_id: str, ai_system_id: str
    ) -> RiskTierDetermination | None:
        if domain_id not in self._readable(scope):
            return None
        stored = await self._stores.systems.get(scope.customer_id, domain_id, ai_system_id)
        current = None if stored is None else stored.system.current_determination_id
        if current is None:
            return None
        determination = await self._stores.determinations.get(
            scope.customer_id, domain_id, cast(str, current)
        )
        return None if determination is None else determination.determination

    async def latest_assessment(
        self, scope: IdentityScope, domain_id: str, ai_system_id: str
    ) -> ImpactAssessment | None:
        """The newest version of the system's most recent assessment (any status)."""
        if domain_id not in self._readable(scope):
            return None
        versions = await self._stores.assessments.list(
            scope.customer_id, domain_id, ai_system_id=ai_system_id, limit=200
        )
        if not versions:
            return None
        newest = max(versions, key=lambda s: (s.assessment.created_at.root, s.assessment.version))
        return newest.assessment
