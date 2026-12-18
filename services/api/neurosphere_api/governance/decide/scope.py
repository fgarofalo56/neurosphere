"""The per-request decision scope and the producer's audit identity (PRP-114 clarification 3).

A producer holds a registered credential, not a NeuroSphere user role, so the decision route has
no derived ``IdentityScope`` to pass to PRP-105's ``PolicyDecider.decide``. It builds one per
request with :func:`decision_scope_for`:

* principal: a ``service_principal`` named after the producer (:func:`producer_pseudonym`), in
  the producer's own cloud and customer (never taken from the request body);
* ``allowed_domains``: the agent's domain only, plus the customer-control domain so
  customer-wide policies apply (the decider reads customer-wide policies only through a
  non-control domain the scope sees, and catalog reads stay inside these two domains);
* ``roles`` and ``allowed_resources``: EMPTY. ``PolicyDecider.decide`` checks no permission (it
  filters by ``allowed_domains``; verified against ``neurosphere_core.governance.policy.decide``)
  and ``CatalogRepository.get_entity`` filters by the same domains, so the scope needs no
  permission at all and is granted none: :func:`neurosphere_core.auth.scope.permits` is False for
  every permission on every target, so the object cannot authorize any route even if it leaked.

The scope is a local of one ``DecideService.decide`` call. It is never attached to the request
(``request.state``), never cached and never returned (``tests/security/decide``).

:func:`producer_audit_scope` is the same shape with only the control domain: the actor of the
``govpolicy.sdk_fail_open_reported`` record.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, Final

from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.audit.content_guard import GUID
from neurosphere_core.auth.scope.hashing import compute_scope_hash
from neurosphere_core.auth.scope.permissions import customer_control_domain_id
from neurosphere_core.scope import IdentityScope

from neurosphere_api.governance.decide.models import AgentFacts
from neurosphere_api.ingest.auth import ProducerRegistration

__all__ = [
    "DECISION_POLICY_VERSION",
    "decision_scope_for",
    "lookup_scope",
    "producer_audit_scope",
    "producer_canonical_id",
    "producer_pseudonym",
]

#: ``policy_version`` of every decision scope (no policy store was read to build it).
DECISION_POLICY_VERSION: Final = "governance-decide-producer"
_SAFE: Final = re.compile(r"^[a-z0-9][a-z0-9_-]{0,100}$")
_LOCATOR: Final = "governance-decide-locator"


def _safe_token(producer_id: str) -> str:
    """The producer id when it is lowercase-safe and not GUID-shaped (audit records refuse raw
    GUIDs), else ``h-`` plus a SHA-256 prefix: stable, never reversible."""
    if _SAFE.fullmatch(producer_id) and not GUID.search(producer_id):
        return producer_id
    return "h-" + hashlib.sha256(producer_id.encode("utf-8")).hexdigest()[:32]


def producer_pseudonym(producer_id: str) -> str:
    """The audit actor pseudonym of a producer (``producer.<id>``)."""
    return "producer." + _safe_token(producer_id)


def producer_canonical_id(cloud: str, customer_id: str, producer_id: str) -> str:
    """``<cloud>:<customer>:ingest:producer:<id>``, the subject the producer admin audits use."""
    return f"{cloud}:{customer_id}:ingest:producer:{_safe_token(producer_id)}"


def _scope(
    cloud: str, customer_id: str, producer_id: str | None, domains: Iterable[str]
) -> IdentityScope:
    if producer_id is None:
        principal_id = f"{cloud}:{customer_id}:neurosphere:service:{_LOCATOR}"
        pseudonym = _LOCATOR
    else:
        principal_id = producer_canonical_id(cloud, customer_id, producer_id)
        pseudonym = producer_pseudonym(producer_id)
    document: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": cloud,
        "customer_id": customer_id,
        "principal": {
            "principal_id": principal_id,
            "principal_pseudonym": pseudonym,
            "principal_kind": "service_principal",
        },
        "roles": [],
        "allowed_domains": sorted(set(domains)),
        "allowed_resources": [],
        "policy_version": DECISION_POLICY_VERSION,
        "derived_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    document["scope_hash"] = compute_scope_hash(document)
    contract = ContractScope.model_validate(document)
    return IdentityScope._from_verified_contract(contract)  # pyright: ignore[reportPrivateUsage]


def decision_scope_for(producer: ProducerRegistration, agent: AgentFacts) -> IdentityScope:
    """The narrow scope of one decision: the agent's domain plus the customer-control domain,
    no role, no resource grant (see the module docstring). The agent must already be permitted
    for the producer (``DecideService`` checked its source); cloud and customer come from the
    producer registration, never from the request."""
    if agent.cloud != producer.cloud or agent.customer_id != producer.customer_id:
        raise ValueError("the agent is outside the producer's cloud or customer")
    control = customer_control_domain_id(producer.cloud, producer.customer_id)
    return _scope(
        producer.cloud, producer.customer_id, producer.producer_id, (agent.domain_id, control)
    )


def lookup_scope(cloud: str, customer_id: str, domains: Iterable[str]) -> IdentityScope:
    """The agent locator's read scope: every registered domain of the producer's customer, no
    role. Used for ONE ``get_entity`` of the asked agent, whose domain, source and lifecycle are
    the only facts kept (``locate.py``); nothing read through it is ever returned."""
    return _scope(cloud, customer_id, None, domains)


def producer_audit_scope(cloud: str, customer_id: str, producer_id: str) -> IdentityScope:
    """The producer as an audit actor: only the control domain, no role, no resource grant."""
    return _scope(
        cloud, customer_id, producer_id, (customer_control_domain_id(cloud, customer_id),)
    )
