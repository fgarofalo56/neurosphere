"""Campaigns and attestations: the API-facing service (PRP-130 item 5).

Authorization is enforced on EVERY path against the SERVER-DERIVED scope, and re-checked at
execution time (core ``permits``, so an expired assignment is refused even when the route
dependency ran first):

* campaigns are created, activated and closed with ``attestation.manage`` on the path domain;
* campaigns and obligations are read with ``data.read``; evidence with ``evidence.read``;
* an obligation id that is not in the path domain (another domain, another customer, or missing)
  is the SAME 404 ``attestation_not_found`` with a recorded ``not_found`` denial;
* who may attest is decided from the catalog, with the CALLER's scope, at attest time, never from
  the body: the person owner linked by an ``owned_by`` edge, or (a group, team or service
  principal owner) a ``catalog.curate`` holder; for an owner record the person it names or a
  ``catalog.curate`` holder. Nobody else; admin has no extra path. A subject with no active owner
  has no accountable person and cannot be attested. The maker of an agent (who first recorded it)
  cannot be the attestor while a different owner exists.
* the attestor is ALWAYS the caller's own person id; a body can name no one.

Integrity: an ``attested`` or ``waived`` obligation is sealed (the store refuses any replace); a
second attestation or a retry after a lost write is ``attestation_sealed`` and counts once; a
correction is a new record, never an edit. Audit details are ids and reason codes only.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Literal

from neurosphere_contracts.risk.v1.attestation import Attestation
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
from neurosphere_core.auth.scope.permissions import Permission, permits
from neurosphere_core.catalog.attestation.directory import SubjectDirectory
from neurosphere_core.catalog.attestation.evidence import MAX_EVIDENCE_ROWS, campaign_evidence
from neurosphere_core.catalog.attestation.models import (
    ALLOWED_STATEMENTS,
    ATTESTATION_ENTITY_TYPE,
    ATTESTATION_NOT_FOUND,
    ATTESTATION_SEALED,
    CAMPAIGN_ENTITY_TYPE,
    CAMPAIGN_NOT_EDITABLE,
    CAMPAIGN_NOT_FOUND,
    DOCUMENT_EXISTS,
    DOCUMENT_MODIFIED,
    OPERATION_ATTEST,
    OPERATION_CAMPAIGN_ACTIVATE,
    OPERATION_CAMPAIGN_CLOSE,
    OPERATION_CAMPAIGN_CREATE,
    PERSON_REQUIRED,
    AttestationCampaign,
    Obligation,
    ObligationMeta,
    StoredCampaign,
    StoredObligation,
    attestation_canonical_id,
    campaign_canonical_id,
    correction_id,
    format_ts,
    invalid,
    not_found,
    parse_ts,
)
from neurosphere_core.catalog.attestation.planner import SubjectFact
from neurosphere_core.catalog.attestation.store import AttestationStores
from neurosphere_core.errors import (
    ForbiddenError,
    InvalidSchemaError,
    NeuroSphereError,
    StaleVersionError,
    ValidationIssue,
)
from neurosphere_core.scope import IdentityScope

__all__ = [
    "ATTESTATION_PERMISSION_MISSING",
    "MAKER_CANNOT_SELF_ATTEST",
    "NOT_ACCOUNTABLE",
    "AttestationService",
    "CampaignInput",
    "PermissionCheck",
    "default_permission_check",
]

ATTESTATION_PERMISSION_MISSING: Final = "attestation_permission_missing"
NOT_ACCOUNTABLE: Final = "attestation_not_accountable"
NO_ACCOUNTABLE_OWNER: Final = "attestation_no_accountable_owner"
MAKER_CANNOT_SELF_ATTEST: Final = "maker_cannot_self_attest"
STATEMENT_NOT_ALLOWED: Final = "attestation_statement_not_allowed"
SUBJECT_UNAVAILABLE: Final = "attestation_subject_unavailable"
CAMPAIGN_EXISTS: Final = "attestation_campaign_exists"
DUE_IN_PAST: Final = "attestation_due_in_past"
NOTHING_TO_CORRECT: Final = "attestation_nothing_to_correct"
INVALID_RECORD: Final = "invalid_attestation_record"
_PERSON: Final = re.compile(
    r"^(commercial|government):[a-z0-9._-]{1,128}:entra:person:p-[0-9a-f]{64}$"
)
_EVIDENCE_ID: Final = re.compile(r"^[A-Za-z0-9._:/=#-]{1,256}$")
_MAX_EVIDENCE_IDS: Final = 50
_log = logging.getLogger(__name__)

PermissionCheck = Callable[[IdentityScope, Permission, str, datetime], bool]
Clock = Callable[[], datetime]


def default_permission_check(
    scope: IdentityScope, permission: Permission, domain_id: str, now: datetime
) -> bool:
    return permits(scope, permission, now=now, domain_id=domain_id)


def _utc_now() -> datetime:
    return datetime.now(UTC)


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


def _require_etag(current: str, given: str) -> None:
    if not given or _bare_etag(current) != _bare_etag(given):
        raise StaleVersionError("the record changed", reason=DOCUMENT_MODIFIED)


def _validated[M: BaseModel](model: type[M], data: dict[str, Any]) -> M:
    """Validation whose issues name locations only, never the submitted value."""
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


@dataclass(frozen=True, slots=True)
class CampaignInput:
    campaign_id: str
    title: str
    attestation_kind: str
    first_due_at: str
    tags: Sequence[str] = ()
    cadence_days: int | None = None
    reminder_offsets_days: Sequence[int] = ()
    escalation_days: int = 7
    valid_for_days: int = 365


class AttestationService:
    """See the module docstring for the rules."""

    def __init__(
        self,
        stores: AttestationStores,
        audit: AuditRepository,
        directory: SubjectDirectory,
        *,
        permission_check: PermissionCheck = default_permission_check,
        clock: Clock = _utc_now,
    ) -> None:
        self._stores = stores
        self._audit = audit
        self._directory = directory
        self._check = permission_check
        self._clock = clock

    @property
    def stores(self) -> AttestationStores:
        return self._stores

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
        entity_type: str = ATTESTATION_ENTITY_TYPE,
    ) -> None:
        subject = None if canonical is None else make_subject(canonical, entity_type)
        try:
            chain = domain_audit_chain_id(scope.customer_id, domain_id)
        except InvalidSchemaError:
            return  # a domain id no chain can encode: the refusal still stands
        await self._audit.append(
            chain, build_denied(ctx, code=code, reason=reason, subject=subject)
        )

    async def _authorize(
        self, scope: IdentityScope, domain_id: str, permission: Permission, ctx: AuditContext
    ) -> None:
        """Execution-time check of ``permission`` on the domain (recorded denial on refusal)."""
        if not self._check(scope, permission, domain_id, self._clock()):
            if domain_id.startswith(f"{scope.cloud}:{scope.customer_id}:"):
                await self._deny(scope, domain_id, ctx, "forbidden", ATTESTATION_PERMISSION_MISSING)
            raise ForbiddenError(
                "the caller lacks the attestation permission in this domain",
                reason=ATTESTATION_PERMISSION_MISSING,
            )

    async def _person(self, scope: IdentityScope, domain_id: str, ctx: AuditContext) -> str:
        person = _principal_id(scope)
        if not _PERSON.fullmatch(person):
            await self._deny(scope, domain_id, ctx, "invalid_schema", PERSON_REQUIRED)
            raise invalid(PERSON_REQUIRED, "/principal", "only a person can do this")
        return person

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

    # -- campaigns -------------------------------------------------------------------------

    async def _campaign(
        self, scope: IdentityScope, domain_id: str, campaign_id: str, ctx: AuditContext
    ) -> StoredCampaign:
        stored = await self._stores.campaigns.get(scope.customer_id, domain_id, campaign_id)
        if stored is None:
            await self._deny(
                scope,
                domain_id,
                ctx,
                "not_found",
                CAMPAIGN_NOT_FOUND,
                campaign_canonical_id(scope.cloud, scope.customer_id, campaign_id),
                CAMPAIGN_ENTITY_TYPE,
            )
            raise not_found(CAMPAIGN_NOT_FOUND)
        return stored

    async def create_campaign(
        self,
        scope: IdentityScope,
        domain_id: str,
        data: CampaignInput,
        *,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> StoredCampaign:
        ctx = self._ctx(scope, correlation_id, OPERATION_CAMPAIGN_CREATE, channel)
        await self._authorize(scope, domain_id, Permission.ATTESTATION_MANAGE, ctx)
        person = await self._person(scope, domain_id, ctx)
        now = format_ts(self._clock())
        campaign = _validated(
            AttestationCampaign,
            {
                "campaign_id": data.campaign_id,
                "cloud": scope.cloud,
                "customer_id": scope.customer_id,
                "domain_id": domain_id,
                "title": data.title,
                "attestation_kind": data.attestation_kind,
                "selector": {"tags": list(data.tags)},
                "first_due_at": data.first_due_at,
                "cadence_days": data.cadence_days,
                "reminder_offsets_days": list(data.reminder_offsets_days),
                "escalation_days": data.escalation_days,
                "valid_for_days": data.valid_for_days,
                "status": "draft",
                "version": 1,
                "created_by": person,
                "created_at": now,
                "updated_at": now,
            },
        )

        async def mutate() -> StoredCampaign:
            try:
                return await self._stores.campaigns.create(campaign)
            except StaleVersionError as exc:
                if exc.reason != DOCUMENT_EXISTS:
                    raise
                raise StaleVersionError(
                    "a campaign with this id exists", reason=CAMPAIGN_EXISTS
                ) from None

        return await self._mutate(
            scope,
            domain_id,
            ctx,
            campaign_canonical_id(scope.cloud, scope.customer_id, data.campaign_id),
            CAMPAIGN_ENTITY_TYPE,
            {"status": "draft", "version": 1, "kind": data.attestation_kind},
            "campaign_drafted",
            mutate,
        )

    async def list_campaigns(
        self,
        scope: IdentityScope,
        domain_id: str,
        *,
        status: str | None = None,
        limit: int = 50,
        correlation_id: str,
    ) -> list[StoredCampaign]:
        ctx = self._ctx(scope, correlation_id, "attestation.campaign_list", "rest")
        await self._authorize(scope, domain_id, Permission.DATA_READ, ctx)
        return await self._stores.campaigns.list(
            scope.customer_id, domain_id, status=status, limit=limit
        )

    async def get_campaign(
        self, scope: IdentityScope, domain_id: str, campaign_id: str, *, correlation_id: str
    ) -> StoredCampaign:
        ctx = self._ctx(scope, correlation_id, "attestation.campaign_read", "rest")
        await self._authorize(scope, domain_id, Permission.DATA_READ, ctx)
        return await self._campaign(scope, domain_id, campaign_id, ctx)

    async def _move(
        self,
        scope: IdentityScope,
        domain_id: str,
        campaign_id: str,
        target: Literal["active", "closed"],
        operation: str,
        detail: str,
        *,
        if_match: str,
        correlation_id: str,
        channel: Channel | None,
    ) -> StoredCampaign:
        ctx = self._ctx(scope, correlation_id, operation, channel)
        await self._authorize(scope, domain_id, Permission.ATTESTATION_MANAGE, ctx)
        stored = await self._campaign(scope, domain_id, campaign_id, ctx)
        _require_etag(stored.etag, if_match)
        current = stored.campaign
        allowed = {"active": ("draft",), "closed": ("draft", "active")}[target]
        if current.status not in allowed:
            raise StaleVersionError("the campaign cannot move", reason=CAMPAIGN_NOT_EDITABLE)
        now = self._clock()
        changes: dict[str, Any] = {
            **current.model_dump(mode="json"),
            "status": target,
            "version": current.version + 1,
            "updated_at": format_ts(now),
        }
        if target == "active":
            if parse_ts(current.first_due_at) <= now:
                raise invalid(DUE_IN_PAST, "/first_due_at", "the first due date has passed")
            changes["activated_at"] = format_ts(now)
        else:
            changes["closed_at"] = format_ts(now)
        moved = _validated(AttestationCampaign, changes)

        async def mutate() -> StoredCampaign:
            return await self._stores.campaigns.replace(moved, if_match=stored.etag)

        return await self._mutate(
            scope,
            domain_id,
            ctx,
            campaign_canonical_id(scope.cloud, scope.customer_id, campaign_id),
            CAMPAIGN_ENTITY_TYPE,
            {"status": target, "version": moved.version},
            detail,
            mutate,
        )

    async def activate_campaign(
        self,
        scope: IdentityScope,
        domain_id: str,
        campaign_id: str,
        *,
        if_match: str,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> StoredCampaign:
        return await self._move(
            scope,
            domain_id,
            campaign_id,
            "active",
            OPERATION_CAMPAIGN_ACTIVATE,
            "campaign_activated",
            if_match=if_match,
            correlation_id=correlation_id,
            channel=channel,
        )

    async def close_campaign(
        self,
        scope: IdentityScope,
        domain_id: str,
        campaign_id: str,
        *,
        if_match: str,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> StoredCampaign:
        return await self._move(
            scope,
            domain_id,
            campaign_id,
            "closed",
            OPERATION_CAMPAIGN_CLOSE,
            "campaign_closed",
            if_match=if_match,
            correlation_id=correlation_id,
            channel=channel,
        )

    async def evidence(
        self, scope: IdentityScope, domain_id: str, campaign_id: str, *, correlation_id: str
    ) -> dict[str, Any]:
        ctx = self._ctx(scope, correlation_id, "attestation.evidence_read", "rest")
        await self._authorize(scope, domain_id, Permission.EVIDENCE_READ, ctx)
        stored = await self._campaign(scope, domain_id, campaign_id, ctx)
        rows: list[Obligation] = []
        after: str | None = None
        truncated = False
        while True:
            page = await self._stores.attestations.list(
                scope.customer_id,
                domain_id,
                campaign_id=campaign_id,
                limit=200,
                after_id=after,
            )
            rows.extend(p.obligation for p in page)
            if len(rows) >= MAX_EVIDENCE_ROWS:
                truncated = len(page) == 200
                break
            if len(page) < 200:
                break
            after = page[-1].obligation.attestation_id
        return campaign_evidence(
            stored.campaign, rows, generated_at=self._clock(), truncated=truncated
        )

    # -- obligations -----------------------------------------------------------------------

    async def _obligation(
        self, scope: IdentityScope, domain_id: str, attestation_id: str, ctx: AuditContext
    ) -> StoredObligation:
        stored = await self._stores.attestations.get(scope.customer_id, domain_id, attestation_id)
        if stored is None:
            await self._deny(
                scope,
                domain_id,
                ctx,
                "not_found",
                ATTESTATION_NOT_FOUND,
                attestation_canonical_id(scope.cloud, scope.customer_id, attestation_id),
            )
            raise not_found(ATTESTATION_NOT_FOUND)
        return stored

    async def list_obligations(
        self,
        scope: IdentityScope,
        domain_id: str,
        *,
        campaign_id: str | None = None,
        status: str | None = None,
        mine: bool = False,
        limit: int = 100,
        after_id: str | None = None,
        correlation_id: str,
    ) -> list[StoredObligation]:
        ctx = self._ctx(scope, correlation_id, "attestation.list", "rest")
        await self._authorize(scope, domain_id, Permission.DATA_READ, ctx)
        store = self._stores.attestations
        if not mine:
            return await store.list(
                scope.customer_id,
                domain_id,
                campaign_id=campaign_id,
                status=status,
                limit=limit,
                after_id=after_id,
            )
        person = _principal_id(scope)
        found = await store.list(
            scope.customer_id,
            domain_id,
            campaign_id=campaign_id,
            status=status,
            person_id=person,
            limit=limit,
            after_id=after_id,
        )
        if self._check(scope, Permission.CATALOG_CURATE, domain_id, self._clock()):
            curated = await store.list(
                scope.customer_id,
                domain_id,
                campaign_id=campaign_id,
                status=status,
                curator_attests=True,
                limit=limit,
                after_id=after_id,
            )
            merged = {s.obligation.attestation_id: s for s in [*found, *curated]}
            found = [merged[k] for k in sorted(merged)][:limit]
        return found

    async def get_obligation(
        self, scope: IdentityScope, domain_id: str, attestation_id: str, *, correlation_id: str
    ) -> StoredObligation:
        ctx = self._ctx(scope, correlation_id, "attestation.read", "rest")
        await self._authorize(scope, domain_id, Permission.DATA_READ, ctx)
        return await self._obligation(scope, domain_id, attestation_id, ctx)

    async def _may_attest(
        self,
        scope: IdentityScope,
        domain_id: str,
        person: str,
        fact: SubjectFact,
        obligation: Obligation,
        ctx: AuditContext,
        canonical: str,
    ) -> None:
        """Raise ``ForbiddenError`` (with a recorded denial) unless ``person`` may attest."""
        active = [o for o in fact.owners if o.active]
        accountable = any(o.is_person and o.principal_id == person for o in active)
        curator_subject = (
            True
            if obligation.attestation.attestation_kind == "owner_recertification"
            else any(not o.is_person for o in active)
        )
        curator = (
            curator_subject
            and bool(active)
            and self._check(scope, Permission.CATALOG_CURATE, domain_id, self._clock())
        )
        if not accountable and not curator:
            reason = NOT_ACCOUNTABLE if active else NO_ACCOUNTABLE_OWNER
            await self._deny(scope, domain_id, ctx, "forbidden", reason, canonical)
            raise ForbiddenError("the caller is not accountable for this subject", reason=reason)
        if (
            obligation.attestation.attestation_kind == "agent_attestation"
            and fact.maker == person
            and any(o.principal_id != person for o in active)
        ):
            await self._deny(
                scope, domain_id, ctx, "forbidden", MAKER_CANNOT_SELF_ATTEST, canonical
            )
            raise ForbiddenError(
                "the maker cannot be the only one to attest their own agent",
                reason=MAKER_CANNOT_SELF_ATTEST,
            )

    async def attest(
        self,
        scope: IdentityScope,
        domain_id: str,
        attestation_id: str,
        statement_code: str,
        evidence_ids: Sequence[str] = (),
        *,
        correct: bool = False,
        if_match: str,
        correlation_id: str,
        channel: Channel | None = "rest",
    ) -> StoredObligation:
        """Record the caller's own statement. ``correct`` writes a NEW record after a sealed one."""
        ctx = self._ctx(scope, correlation_id, OPERATION_ATTEST, channel)
        await self._authorize(scope, domain_id, Permission.DATA_READ, ctx)
        person = await self._person(scope, domain_id, ctx)
        stored = await self._obligation(scope, domain_id, attestation_id, ctx)
        current = stored.obligation
        canonical = attestation_canonical_id(scope.cloud, scope.customer_id, attestation_id)
        kind = current.attestation.attestation_kind
        # Authorization first: a caller who may not attest learns nothing about the ETag, the
        # statement rules or the record's state beyond what a reader already sees.
        fact = await self._directory.fact(
            scope, current.subject_id, self._clock(), with_maker=kind == "agent_attestation"
        )
        if fact is None or not fact.active:
            raise StaleVersionError("the subject is not available", reason=SUBJECT_UNAVAILABLE)
        await self._may_attest(scope, domain_id, person, fact, current, ctx, canonical)
        sealed = current.status in ("attested", "waived")
        if sealed and not correct:
            raise StaleVersionError("this record is sealed", reason=ATTESTATION_SEALED)
        _require_etag(stored.etag, if_match)
        if statement_code not in ALLOWED_STATEMENTS[kind]:
            raise invalid(STATEMENT_NOT_ALLOWED, "/statement_code", "not a statement for this kind")
        evidence = list(dict.fromkeys(evidence_ids))
        if len(evidence) > _MAX_EVIDENCE_IDS - 1 or any(
            not _EVIDENCE_ID.fullmatch(e) for e in evidence
        ):
            raise invalid(INVALID_RECORD, "/evidence_ids", "up to 49 well-formed evidence ids")
        if correct and not sealed:
            raise StaleVersionError("nothing to correct yet", reason=NOTHING_TO_CORRECT)
        now = format_ts(self._clock())
        record = current.attestation.model_dump(mode="json")
        record.update(
            status="attested",
            statement_code=statement_code,
            attested_by=person,
            attested_at=now,
        )
        if correct:
            record["attestation_id"] = correction_id(
                attestation_id,
                len(
                    await self._stores.attestations.corrections_of(
                        scope.customer_id, domain_id, attestation_id
                    )
                )
                + 1,
            )
            evidence = [attestation_id, *evidence]
        record["evidence_ids"] = evidence
        meta = ObligationMeta.model_validate(
            {
                **current.meta.model_dump(),
                "reminders_sent": current.meta.reminders_sent if not correct else (),
                "review_item_id": None if correct else current.meta.review_item_id,
                "review_state": None if correct else current.meta.review_state,
                "waived_at": None,
                "waived_reviewer": None,
                "corrects": attestation_id if correct else None,
            }
        )
        made = Obligation(attestation=_validated(Attestation, record), meta=meta)

        async def mutate() -> StoredObligation:
            if correct:
                return await self._stores.attestations.create(made)
            return await self._stores.attestations.replace(made, if_match=stored.etag)

        try:
            return await self._mutate(
                scope,
                domain_id,
                ctx,
                attestation_canonical_id(scope.cloud, scope.customer_id, made.attestation_id),
                ATTESTATION_ENTITY_TYPE,
                {"status": "attested", "statement_code": statement_code, "cycle": meta.cycle},
                "attestation_recorded",
                mutate,
            )
        except StaleVersionError as exc:
            if exc.reason == DOCUMENT_EXISTS:
                raise StaleVersionError(
                    "that correction was already recorded", reason=ATTESTATION_SEALED
                ) from None
            raise
