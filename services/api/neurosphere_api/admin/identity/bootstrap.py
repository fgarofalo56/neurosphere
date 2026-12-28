"""First-administrator bootstrap: the deployment owner's own policy-store row (issue #730).

The action executor and the reviewer check read the policy store and nothing else, so an owner who
is known only through ``NS_AUTH_ROLE_MAPPINGS`` (Entra) can be neither maker nor approver, and on a
generic OIDC deployment nobody can be an administrator at all. An administrator cannot write their
own row (``self_modification_forbidden``), so the deployment writes the first one, once.

What it writes, per configured owner, under :data:`ASSIGNMENT_ADMIN` and :data:`ASSIGNMENT_STEWARD`:

* ``admin`` on the customer control domain and on the ordinary domains below. ``policy.manage``
  exists in no other role, and an administrator may only name domains they manage themselves.
* ``domain_steward`` on the ordinary domains only (left out when there are none). It is the
  smallest role that holds ``action.propose``, ``action.execute`` and ``action.approve``. Nobody
  approves their own action: that check compares principals, not roles.
* The ordinary domains are the ones registered and active at that moment plus, on OIDC, the ones
  listed in ``NS_AUTH_OIDC_OWNER_DOMAINS``. A domain registered later is never added.
* Both assignments expire after :data:`ROW_LIFETIME` (C7). Nothing here renews them.

Rules:

* It runs from the composition's startup hook only. No route reaches it and it reads no request.
* It creates, never changes: an owner who has a row, in whatever state, is left alone.
* It runs once per owner. A marker document in the same store (:func:`marker_id`, a principal that
  no token can present, with no role) survives the row, so a removed row stays removed.
* A revoked owner gets the marker and no row.
* Two replicas that start together: the store's create-only write lets exactly one row through.
* Every step is audited under :data:`BOOTSTRAP_ACTOR`: a ``before`` and an ``after`` record on the
  chain of every domain named, or one ``after`` record on the control domain's chain when there was
  nothing to write. A failed ``before`` record means no write.
* A failure is logged by reason code and writes no marker, so the next start tries again. No log
  line holds an object id, a subject or a principal id.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal

from neurosphere_contracts.actions.v1.actor import Actor
from neurosphere_contracts.audit.v1.audit_record import Subject
from neurosphere_core.audit import (
    AuditContext,
    AuditRepository,
    build_after,
    build_before,
    domain_audit_chain_id,
    make_subject,
)
from neurosphere_core.audit.canonical import sha256_digest
from neurosphere_core.auth.revocation import RevocationHookRegistry, RevocationStore
from neurosphere_core.auth.scope import (
    DomainDirectory,
    PolicyRoleAssignment,
    PrincipalPolicy,
    PrincipalPseudonymizer,
    Role,
    ScopeDerivationConfig,
    customer_control_domain_id,
    principal_document_id,
)
from neurosphere_core.auth.scope.policy_admin import PolicyAdminRepository, empty_principal_policy
from neurosphere_core.errors import (
    DependencyTransientError,
    InvalidSchemaError,
    NeuroSphereError,
    StaleVersionError,
)

__all__ = [
    "ASSIGNMENT_ADMIN",
    "ASSIGNMENT_STEWARD",
    "BOOTSTRAP_ACTOR",
    "BOOTSTRAP_OPERATION",
    "ROW_LIFETIME",
    "FirstAdminBootstrap",
    "marker_id",
    "usable_owner_domains",
]

BOOTSTRAP_OPERATION: Final = "policy.first_admin_bootstrap"
ASSIGNMENT_ADMIN: Final = "first-admin-bootstrap-admin"
ASSIGNMENT_STEWARD: Final = "first-admin-bootstrap-steward"
ROW_LIFETIME: Final = timedelta(days=365)
#: Bound of one owner's bootstrap, store and audit calls included.
OWNER_TIMEOUT_SECONDS: Final = 60.0
#: The registry lists at most this many domains; a full page may be cut off, so it is refused.
MAX_DOMAINS: Final = 1000
_REASON: Final = "first_admin_bootstrap"
BOOTSTRAP_ACTOR: Final = Actor(
    principal_pseudonym="first-admin-bootstrap",
    principal_kind="service_principal",
    on_behalf_of=None,
)
BOOTSTRAP_SCOPE_HASH: Final = sha256_digest({"system_scope": "neurosphere.first-admin-bootstrap"})

Outcome = Literal["already_ran", "row_written", "row_exists", "owner_revoked"]

_log = logging.getLogger("neurosphere_api.admin.identity")


def marker_id(principal_id: str) -> str:
    """The id of the "bootstrap ran" document of ``principal_id``.

    Not of the ``...:entra:person:p-<hex>`` form every derived principal has, so no token resolves
    to it and the admin routes refuse it as a target.
    """
    cloud, customer, *_, pseudonym = principal_id.split(":")
    return f"{cloud}:{customer}:neurosphere:principal:bootstrap.{pseudonym}"


@dataclass(frozen=True, slots=True)
class FirstAdminBootstrap:
    """Writes the owners' rows. ``audit`` and the directory resolve late-published stores."""

    binding: ScopeDerivationConfig
    #: Entra object ids or the OIDC subject, exactly as the token presents them.
    owners: tuple[str, ...]
    extra_domains: tuple[str, ...]
    pseudonymizer: PrincipalPseudonymizer
    store: PolicyAdminRepository
    revocations: RevocationStore
    directory: DomainDirectory
    audit: Callable[[], AuditRepository | None]
    clock: Callable[[], float]
    cache_hooks: RevocationHookRegistry | None = None

    async def run(self) -> None:
        """The startup hook. Never raises: a start without the row is a start without access."""
        for owner in self.owners:
            try:
                async with asyncio.timeout(OWNER_TIMEOUT_SECONDS):
                    outcome = await self.ensure(owner)
            except Exception as exc:
                reason = exc.reason if isinstance(exc, NeuroSphereError) else None
                _log.error("first administrator bootstrap failed: %s", reason or type(exc).__name__)
            else:
                _log.info("first administrator bootstrap: %s", outcome)

    async def ensure(self, owner: str) -> Outcome:
        principal_id = self.pseudonymizer.principal_id(
            cloud=self.binding.cloud,
            customer_id=self.binding.customer_id,
            tenant_id=self.binding.tenant_id,
            object_id=owner,
            kind="user",
        )
        customer = self.binding.customer_id
        if await self.store.get_with_etag(customer, marker_id(principal_id)) is not None:
            return "already_ran"
        outcome: Outcome
        if (found := await self.store.get_with_etag(customer, principal_id)) is not None:
            outcome = "row_exists"
            await self._record_skip(principal_id, found[0], outcome)
        elif await self.revocations.get(principal_id) is not None:
            outcome = "owner_revoked"
            await self._record_skip(principal_id, None, outcome)
        else:
            outcome = await self._write_row(principal_id)
        await self._write_marker(principal_id)
        return outcome

    # -- the row -----------------------------------------------------------------------------

    async def _domains(self) -> tuple[str, ...]:
        """The ordinary domains of the row. A domain that cannot name an audit chain is left out:
        no change on it could ever be audited."""
        customer = self.binding.customer_id
        control = customer_control_domain_id(self.binding.cloud.value, customer)
        registered = await self.directory.active_domain_ids(customer)
        if len(registered) >= MAX_DOMAINS:
            raise DependencyTransientError(
                "too many domains for the bootstrap row", reason="role_mapping_domain_overflow"
            )
        return tuple(
            domain
            for domain in sorted({*registered, *self.extra_domains} - {control})
            if self._chain(domain) is not None
        )

    def _chain(self, domain_id: str) -> str | None:
        try:
            return domain_audit_chain_id(self.binding.customer_id, domain_id)
        except InvalidSchemaError:
            return None

    def _row(self, principal_id: str, control: str, domains: tuple[str, ...]) -> PrincipalPolicy:
        expires_at = datetime.fromtimestamp(self.clock(), UTC) + ROW_LIFETIME
        assignments = [
            PolicyRoleAssignment(
                assignment_id=ASSIGNMENT_ADMIN,
                role=Role.ADMIN,
                domain_ids=(control, *domains),
                expires_at=expires_at,
                reason=_REASON,
            )
        ]
        if domains:
            assignments.append(
                PolicyRoleAssignment(
                    assignment_id=ASSIGNMENT_STEWARD,
                    role=Role.DOMAIN_STEWARD,
                    domain_ids=domains,
                    expires_at=expires_at,
                    reason=_REASON,
                )
            )
        return PrincipalPolicy(
            id=principal_document_id(principal_id),
            customer_id=self.binding.customer_id,
            principal_id=principal_id,
            domain_memberships=tuple(sorted((control, *domains))),
            role_assignments=tuple(assignments),
        )

    async def _write_row(self, principal_id: str) -> Outcome:
        control = customer_control_domain_id(self.binding.cloud.value, self.binding.customer_id)
        domains = await self._domains()
        row = self._row(principal_id, control, domains)
        chains = [domain_audit_chain_id(self.binding.customer_id, d) for d in (control, *domains)]
        audit, ctx = self._audit(), self._context()
        before = _subject(principal_id, None)
        for chain in chains:
            await audit.append(chain, build_before(ctx, before))
        try:
            etag = await self.store.put_principal_policy(row, if_match=None)
        except Exception as exc:
            code = exc.code if isinstance(exc, NeuroSphereError) else "dependency_transient"
            failed = build_after(ctx, before, result="failed", verified=False, detail=code)
            for chain in chains:
                await audit.append(chain, failed)
            if isinstance(exc, StaleVersionError) and await self._row_exists(principal_id):
                return "row_exists"  # another replica, or an administrator, was first
            raise
        if self.cache_hooks is not None:
            await self.cache_hooks.invalidate_caches(principal_id)
        written = _subject(principal_id, row, etag)
        for chain in chains:
            await audit.append(chain, build_after(ctx, written, result="succeeded", verified=True))
        return "row_written"

    async def _row_exists(self, principal_id: str) -> bool:
        return await self.store.get_with_etag(self.binding.customer_id, principal_id) is not None

    # -- the marker and the audit trail --------------------------------------------------------

    async def _write_marker(self, principal_id: str) -> None:
        marker = empty_principal_policy(self.binding.customer_id, marker_id(principal_id))
        try:
            await self.store.put_principal_policy(marker, if_match=None)
        except StaleVersionError:
            if not await self._row_exists(marker.principal_id):
                raise  # not the other replica's marker: the policy head was contended

    async def _record_skip(
        self, principal_id: str, row: PrincipalPolicy | None, detail: Outcome
    ) -> None:
        control = customer_control_domain_id(self.binding.cloud.value, self.binding.customer_id)
        chain = domain_audit_chain_id(self.binding.customer_id, control)
        record = build_after(
            self._context(),
            _subject(principal_id, row),
            result="succeeded",
            verified=False,
            detail=detail,
        )
        await self._audit().append(chain, record)

    def _audit(self) -> AuditRepository:
        audit = self.audit()
        if audit is None:
            raise DependencyTransientError(
                "audit store is not configured", reason="audit_store_unconfigured"
            )
        return audit

    @staticmethod
    def _context() -> AuditContext:
        return AuditContext.model_validate(
            {
                "actor": BOOTSTRAP_ACTOR,
                "scope_hash": BOOTSTRAP_SCOPE_HASH,
                "correlation_id": f"corr-{uuid.uuid4().hex}",
                "operation": BOOTSTRAP_OPERATION,
                "channel": None,
            }
        )


def _subject(principal_id: str, row: PrincipalPolicy | None, version: str | None = None) -> Subject:
    return make_subject(
        principal_id,
        principal_id.split(":")[3],
        target_version=version,
        state={"exists": False} if row is None else row.model_dump(mode="json"),
    )


def usable_owner_domains(domains: Sequence[str], binding: ScopeDerivationConfig) -> bool:
    """Every configured domain is an ordinary domain of this deployment that can be audited."""
    cloud, customer = binding.cloud.value, binding.customer_id
    control = customer_control_domain_id(cloud, customer)
    try:
        for domain in domains:
            domain_audit_chain_id(customer, domain)
    except InvalidSchemaError:
        return False
    return all(d.startswith(f"{cloud}:{customer}:") and d != control for d in domains)
