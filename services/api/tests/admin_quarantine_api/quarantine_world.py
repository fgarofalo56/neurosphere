"""Harness for the quarantine read API tests (PRP-79 item 3).

Composes the REAL authz builder, a stub data builder (in-memory audit) and the REAL quarantine
builder over a fake ``BlobContainer`` that records every call. Principals as in the producer tests:
``CUSTOMER_ADMIN`` (customer-level), ``DOMAIN_ADMIN`` (FINANCE only) and ``ANALYST``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    CUSTOMER,
    FINANCE,
    POLICY_VERSION,
    FakeClock,
    make_validator,
    role,
)
from azure.core.exceptions import ResourceNotFoundError
from neurosphere_api.runtime import CompositionOverrides
from neurosphere_api.runtime.builders import AUDIT_REPOSITORY, BuildContext, BuilderSpec
from neurosphere_api.runtime.builders import authz as authz_builder
from neurosphere_api.runtime.builders import quarantine as quarantine_builder
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.revocation import InMemoryRevocationStore
from neurosphere_core.auth.scope import (
    InMemoryPolicyRepository,
    PolicyHead,
    PrincipalPolicy,
    Role,
    customer_control_domain_id,
    principal_document_id,
)
from neurosphere_core.cloud import Settings
from neurosphere_workers.ingestion.models import QuarantineRecord
from neurosphere_workers.ingestion.reasons import QuarantineReason
from neurosphere_workers.quarantine.blob import (
    record_blob_name,
    record_metadata,
    replayed_blob_name,
)
from runtime_api import runtime_helpers  # pyright: ignore[reportMissingImports]
from runtime_api.runtime_helpers import Composed, compose  # pyright: ignore[reportMissingImports]

__all__ = [
    "ANALYST",
    "BASE",
    "CUSTOMER",
    "CUSTOMER_ADMIN",
    "DOMAIN_ADMIN",
    "OTHER_CUSTOMER",
    "FakeContainer",
    "QuarantineWorld",
    "configure_env",
    "doc_id_for",
    "make_record",
]

CUSTOMER_ADMIN = "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e"
DOMAIN_ADMIN = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
ANALYST = "3c4d5e6f-7a8b-4c9d-8e1f-2a3b4c5d6e7f"
CONTROL = customer_control_domain_id("commercial", CUSTOMER)
OTHER_CUSTOMER = "fabrikam"
BASE = "/api/v1/admin/quarantine"
T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def configure_env(monkeypatch: Any) -> None:
    runtime_helpers.configure_auth_env(monkeypatch)


def doc_id_for(n: int) -> str:
    return hashlib.sha256(f"doc-{n}".encode()).hexdigest()


def make_record(
    n: int,
    *,
    reason: QuarantineReason = QuarantineReason.INVALID_SCHEMA,
    customer_id: str | None = CUSTOMER,
    day: int = 1,
    payload: dict[str, Any] | None = None,
    sha: bool = False,
) -> QuarantineRecord:
    when = T0.replace(day=day) + timedelta(minutes=n)
    return QuarantineRecord(
        doc_id=doc_id_for(n),
        reason=reason,
        attempts=2,
        partition_id="0",
        offset=str(n),
        sequence_number=n,
        enqueued_time=when,
        quarantined_at=when,
        customer_id=customer_id,
        source_id="src-app",
        event_id=f"ev-{n}",
        payload=None if sha else (payload if payload is not None else {"event_id": f"ev-{n}"}),
        payload_sha256="a" * 64 if sha else None,
        payload_bytes=10 if sha else None,
    )


@dataclass
class _Item:
    name: str
    metadata: Mapping[str, str] | None


class _Download:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def readall(self) -> bytes:
        return self._data


@dataclass
class FakeContainer:
    """In-memory ``BlobContainer``; ``calls`` logs every storage touch."""

    blobs: dict[str, tuple[bytes, dict[str, str]]] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)
    listed: int = 0

    def put(self, record: QuarantineRecord, *, meta: dict[str, str] | None = None) -> None:
        self.blobs[record_blob_name(record.doc_id)] = (
            record.model_dump_json().encode(),
            record_metadata(record) if meta is None else meta,
        )

    def put_raw(self, name: str, data: bytes, meta: dict[str, str] | None = None) -> None:
        self.blobs[name] = (data, meta or {})

    def mark_replayed(self, doc_id: str) -> None:
        self.blobs[replayed_blob_name(doc_id)] = (json.dumps({"doc_id": doc_id}).encode(), {})

    async def upload_blob(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append("upload")
        raise AssertionError("the read API never writes")

    async def download_blob(self, blob: str) -> _Download:
        self.calls.append(f"download:{blob}")
        if blob not in self.blobs:
            raise ResourceNotFoundError("missing")
        return _Download(self.blobs[blob][0])

    def list_blobs(
        self, name_starts_with: str | None = None, include: list[str] | None = None
    ) -> AsyncIterator[_Item]:
        self.calls.append(f"list:{name_starts_with}")
        names = sorted(n for n in self.blobs if n.startswith(name_starts_with or ""))

        async def gen() -> AsyncIterator[_Item]:
            for name in names:
                self.listed += 1
                yield _Item(name, self.blobs[name][1])

        return gen()


def _doc(object_id: str, memberships: tuple[str, ...], *roles: Any) -> PrincipalPolicy:
    principal = str(runtime_helpers.composed_principal_id(object_id))
    return PrincipalPolicy(
        id=principal_document_id(principal),
        customer_id=CUSTOMER,
        principal_id=principal,
        domain_memberships=memberships,
        role_assignments=tuple(roles),
    )


def seeded_policies() -> InMemoryPolicyRepository:
    repo = InMemoryPolicyRepository()
    repo.put_head(PolicyHead(customer_id=CUSTOMER, policy_version=POLICY_VERSION))
    repo.put_principal(_doc(CUSTOMER_ADMIN, (FINANCE, CONTROL), role(Role.ADMIN, FINANCE, CONTROL)))
    repo.put_principal(_doc(DOMAIN_ADMIN, (FINANCE,), role(Role.ADMIN, FINANCE)))
    repo.put_principal(_doc(ANALYST, (FINANCE,), role(Role.ANALYST, FINANCE)))
    return repo


@dataclass
class QuarantineWorld:
    composed: Composed
    container: FakeContainer
    audit_store: InMemoryAuditStore

    def auth(self, object_id: str = CUSTOMER_ADMIN) -> dict[str, str]:
        return self.composed.auth(object_id)

    def client(self) -> Any:
        return self.composed.client()

    def audit_text(self) -> str:
        chains = {chain for (chain, _doc) in self.audit_store._docs}  # pyright: ignore[reportPrivateUsage]
        docs: list[Any] = []
        for chain in sorted(chains):
            docs.extend(self.audit_store.raw_documents(chain))
        return json.dumps(docs, default=str)

    @classmethod
    def build(
        cls, container: FakeContainer | None = None, *, configured: bool = True
    ) -> QuarantineWorld:
        clock = FakeClock()
        fake = container if container is not None else FakeContainer()
        audit_store = InMemoryAuditStore()
        audit = AuditRepository(audit_store)

        def build_data(ctx: BuildContext) -> None:
            ctx.publish(AUDIT_REPOSITORY, audit)
            ctx.ok("audit")

        backends: dict[str, Any] = {"quarantine_container": fake} if configured else {}
        overrides = CompositionOverrides(
            authenticator=make_validator(clock),
            policy_repository=seeded_policies(),
            revocation_store=InMemoryRevocationStore(clock=clock),
            clock=clock,
            backends=backends,
        )
        chain = (
            authz_builder.BUILDER,
            BuilderSpec("stub-data", ("audit",), build_data),
            quarantine_builder.BUILDER,
        )
        composed = compose(overrides, builders=chain, clock=clock, settings=Settings(env="local"))
        return cls(composed, fake, audit_store)
