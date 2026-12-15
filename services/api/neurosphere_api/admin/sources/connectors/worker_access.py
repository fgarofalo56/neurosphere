"""Ingestion-worker access to a connector's domains (issue #540).

A connector role writes into its configured domain(s) under the WORKER's own derived scope, and
that scope comes only from the policy store: a domain is in ``allowed_domains`` when the worker
principal has a domain membership AND a role assignment with ``data.read`` naming it. Nothing
granted that when an admin created a connector, so the role failed on every tick. This module
reports and fixes that explicitly, never with a bypass:

* ``GET``    reports per domain whether the worker principal currently has access;
* ``POST``   grants it: a domain membership plus the ``viewer`` role assignment
  :data:`ASSIGNMENT_ID` for the worker principal on the connector's domains;
* ``DELETE`` revokes it for the domains no other non-retired connector config names.

Every write goes through the existing :class:`IdentityAdminService` (its checks, audit chains,
ETag handling and cache invalidation); nothing here touches the policy store. The caller needs
customer-level ``config.manage`` (route) AND ``policy.manage`` on every named domain (the identity
service; else 403 ``policy_manage_required``). The worker principal id is derived server-side
from the configured worker object id and the deployment tenant; callers never see or send a
pseudonym.

Revoking is conservative: it only touches domains held through :data:`ASSIGNMENT_ID`, and removes
the domain membership only when no other role assignment of the worker names the domain.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from neurosphere_contracts.admin.v1.admin_config_document import AdminConfigDocument
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_contracts.admin.v1.domain_membership_change import DomainMembershipChange
from neurosphere_contracts.admin.v1.role_assignment_change import RoleAssignmentChange
from neurosphere_core.admin import MAX_LIST_LIMIT
from neurosphere_core.auth.scope import Permission, PrincipalPolicy, Role, role_permissions
from neurosphere_core.errors import CapabilityUnavailableError, InternalError
from pydantic import BaseModel, ConfigDict

from neurosphere_api.admin.identity.service import IdentityAdminService
from neurosphere_api.admin.sources.connectors.service import ConnectorAdminPlane

__all__ = [
    "ASSIGNMENT_ID",
    "WorkerAccessDomain",
    "WorkerAccessService",
    "WorkerAccessView",
]

#: The one role assignment this feature owns on the worker principal (role ``viewer``).
ASSIGNMENT_ID: Final = "ingestion-worker-data-read"
_GRANT_REASON: Final = "connector_worker_access"
_REVOKE_REASON: Final = "connector_worker_access_revoked"
_SCHEMA: Final = "1.0.0"
#: The most connector configurations one read returns. The store has no cursor, so a result that
#: fills the limit may be truncated and a revoke then fails closed (``connector_list_truncated``).
_LIMIT: Final = MAX_LIST_LIMIT
_UNMANAGED_REASON: Final = "worker_assignment_spans_unmanaged_domains"


class WorkerAccessDomain(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_id: str
    has_access: bool


class WorkerAccessView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connector_id: str
    #: False when the deployment has no worker object id (nothing can be reported or granted).
    worker_configured: bool
    #: True when the worker has access to EVERY domain of the connector.
    has_access: bool
    #: True when the caller holds ``policy.manage`` on every domain of the connector.
    can_grant: bool
    domains: list[WorkerAccessDomain]
    #: Revoke only: domains left untouched because another connector config still names them.
    retained_domains: list[str] = []


def _worker_has(policy: PrincipalPolicy | None, domain: str, now: datetime) -> bool:
    """Membership plus a live role assignment with ``data.read`` on ``domain``."""
    if policy is None or domain not in policy.domain_memberships:
        return False
    return _role_covers(policy, domain, now)


def _role_covers(policy: PrincipalPolicy | None, domain: str, now: datetime) -> bool:
    """A live role assignment with ``data.read`` names ``domain`` (membership not considered)."""
    if policy is None:
        return False
    for assignment in policy.role_assignments:
        if domain not in assignment.domain_ids:
            continue
        if assignment.expires_at is not None and assignment.expires_at <= now:
            continue
        if Permission.DATA_READ in role_permissions(assignment.role):
            return True
    return False


def _owned(policy: PrincipalPolicy | None) -> tuple[str, ...]:
    if policy is None:
        return ()
    for assignment in policy.role_assignments:
        if assignment.assignment_id == ASSIGNMENT_ID:
            return tuple(assignment.domain_ids)
    return ()


def _domains_of(document: AdminConfigDocument) -> list[str]:
    body = document.body
    if not isinstance(body, ConnectorConfig):
        raise InternalError("the stored document is not a connector configuration")
    return [d.root for d in body.domain_ids]


@dataclass(frozen=True)
class _Loaded:
    policy: PrincipalPolicy | None
    etag: str | None


class WorkerAccessService:
    def __init__(
        self, plane: ConnectorAdminPlane, identity: IdentityAdminService, customer_id: str
    ) -> None:
        self._plane = plane
        self._identity = identity
        self._customer = customer_id

    # -- helpers -------------------------------------------------------------------------------

    def _worker(self) -> str | None:
        return self._plane.worker_principal()

    def _require_worker(self) -> str:
        worker = self._worker()
        if worker is None:
            raise CapabilityUnavailableError(
                "worker_identity_unconfigured",
                "the ingestion worker identity is not configured on this deployment "
                "(NS_WORKER_OBJECT_ID)",
            )
        return worker

    async def _document(self, config_id: str) -> AdminConfigDocument:
        return await self._plane.admin.get(self._customer, config_id)

    async def _load(self, worker: str) -> _Loaded:
        found = await self._identity.load_policy(worker)
        return _Loaded(None, None) if found is None else _Loaded(found[0], found[1])

    async def _view(
        self,
        config_id: str,
        domains: list[str],
        worker: str | None,
        retained: Iterable[str] = (),
    ) -> WorkerAccessView:
        loaded = await self._load(worker) if worker is not None else _Loaded(None, None)
        now = self._identity.now
        entries = [
            WorkerAccessDomain(
                domain_id=d,
                has_access=worker is not None and _worker_has(loaded.policy, d, now),
            )
            for d in domains
        ]
        managed = self._identity.managed_domains()
        return WorkerAccessView(
            connector_id=config_id,
            worker_configured=worker is not None,
            has_access=bool(entries) and all(e.has_access for e in entries),
            can_grant=all(d in managed for d in domains),
            domains=entries,
            retained_domains=sorted(retained),
        )

    # -- operations ----------------------------------------------------------------------------

    async def report(self, config_id: str) -> WorkerAccessView:
        document = await self._document(config_id)
        return await self._view(config_id, _domains_of(document), self._worker())

    async def grant(self, config_id: str) -> WorkerAccessView:
        document = await self._document(config_id)
        domains = _domains_of(document)
        await self._identity.require_policy_manage(domains)
        if document.status == "retired":
            raise CapabilityUnavailableError(
                "connector_retired", "a retired connector cannot be granted worker access"
            )
        worker = self._require_worker()
        loaded = await self._load(worker)
        policy, etag = loaded.policy, loaded.etag
        now = self._identity.now
        missing_role = {d for d in domains if not _role_covers(policy, d, now)}
        if missing_role:
            # The shared assignment is rewritten whole: refuse BEFORE any write when it already
            # names domains the caller cannot manage (the role write would fail after the
            # membership write otherwise, leaving the change half applied).
            await self._require_owned_managed(policy)
        members = set(policy.domain_memberships) if policy is not None else set()
        for domain in sorted(set(domains) - members):
            result = await self._identity.change_membership(
                worker,
                domain,
                DomainMembershipChange.model_validate(
                    {
                        "schema_version": _SCHEMA,
                        "op": "add",
                        "principal_id": worker,
                        "domain_id": domain,
                        "reason": _GRANT_REASON,
                    }
                ),
                etag,
            )
            etag = result.etag
        if missing_role:
            wanted = sorted(set(_owned(policy)) | missing_role)
            await self._identity.put_role(
                worker, ASSIGNMENT_ID, self._role_change(worker, wanted), etag
            )
        return await self._view(config_id, domains, worker)

    async def revoke(self, config_id: str) -> WorkerAccessView:
        document = await self._document(config_id)
        domains = _domains_of(document)
        await self._identity.require_policy_manage(domains)
        worker = self._require_worker()
        shared = await self._domains_of_other_configs(config_id)
        retained = sorted(set(domains) & shared)
        removable = [d for d in domains if d not in shared]
        loaded = await self._load(worker)
        policy, etag = loaded.policy, loaded.etag
        if policy is None:
            return await self._view(config_id, domains, worker, retained)
        owned = _owned(policy)
        drop = [d for d in removable if d in owned]
        if drop:
            await self._require_owned_managed(policy)
            keep = [d for d in owned if d not in drop]
            if keep:
                result = await self._identity.put_role(
                    worker, ASSIGNMENT_ID, self._role_change(worker, keep), etag
                )
            else:
                result = await self._identity.remove_role(
                    worker, ASSIGNMENT_ID, reason=_REVOKE_REASON, if_match=etag
                )
            etag = result.etag
            others = {
                d
                for a in policy.role_assignments
                if a.assignment_id != ASSIGNMENT_ID
                for d in a.domain_ids
            }
            for domain in drop:
                if domain in others or domain not in policy.domain_memberships:
                    continue
                result = await self._identity.change_membership(
                    worker,
                    domain,
                    DomainMembershipChange.model_validate(
                        {
                            "schema_version": _SCHEMA,
                            "op": "remove",
                            "principal_id": worker,
                            "domain_id": domain,
                            "reason": _REVOKE_REASON,
                        }
                    ),
                    etag,
                )
                etag = result.etag
        return await self._view(config_id, domains, worker, retained)

    async def _require_owned_managed(self, policy: PrincipalPolicy | None) -> None:
        """403 unless the caller manages every domain the shared assignment already names."""
        managed = self._identity.managed_domains()
        if any(d not in managed for d in _owned(policy)):
            raise await self._identity.refuse(
                _UNMANAGED_REASON,
                "the worker's shared assignment names domains you cannot manage",
            )

    async def _domains_of_other_configs(self, config_id: str) -> set[str]:
        documents = await self._plane.admin.list(
            self._customer, connector_kind=None, include_retired=False, limit=_LIMIT
        )
        if len(documents) >= _LIMIT:
            # No cursor: a full page may hide connectors that still name a domain. Revoking on a
            # partial view could remove access another connector needs, so refuse.
            raise CapabilityUnavailableError(
                "connector_list_truncated",
                "too many connector configurations to confirm which domains are still in use",
            )
        named: set[str] = set()
        for document in documents:
            body = document.body
            if isinstance(body, ConnectorConfig) and body.connector_id.root != config_id:
                named.update(d.root for d in body.domain_ids)
        return named

    @staticmethod
    def _role_change(worker: str, domains: list[str]) -> RoleAssignmentChange:
        return RoleAssignmentChange.model_validate(
            {
                "schema_version": _SCHEMA,
                "op": "assign",
                "principal_id": worker,
                "assignment_id": ASSIGNMENT_ID,
                "role": Role.VIEWER.value,
                "domain_ids": domains,
                "reason": _GRANT_REASON,
            }
        )
