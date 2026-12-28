"""One deployment whose stores outlive a restart: ``start`` composes the API again over them.

The authz, admin_platform and admin builders are the real ones; only the data builder is replaced
(in-memory audit). Entering the client runs the lifespan, and with it the startup hooks.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    AUDIENCE,
    CUSTOMER,
    TENANT,
    FakeClock,
    dev_issuer,
    make_validator,
)
from authz_oidc.oidc_app import (  # pyright: ignore[reportMissingImports]
    LABEL,
    oidc_env,
    provider,
    token,
)
from fastapi.testclient import TestClient
from neurosphere_api.runtime import CompositionOverrides
from neurosphere_api.runtime.builders import AUDIT_REPOSITORY, BuildContext, BuilderSpec
from neurosphere_api.runtime.builders import admin as admin_builder
from neurosphere_api.runtime.builders import admin_platform as admin_platform_builder
from neurosphere_api.runtime.builders import authz as authz_builder
from neurosphere_api.runtime.pseudonym import local_dev_pseudonym_key
from neurosphere_contracts.admin.v1.domain_definition import DomainDefinition
from neurosphere_core.actions.recheck import PolicyPermissionRechecker
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.admin.platform import DomainAdmin
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.auth.revocation import InMemoryRevocationStore
from neurosphere_core.auth.scope import (
    InMemoryPolicyRepository,
    NoRevocationCheck,
    PrincipalPolicy,
    PrincipalPseudonymizer,
    customer_control_domain_id,
)
from neurosphere_core.auth.scope.policy_admin import InMemoryPolicyAdminRepository
from neurosphere_core.cloud import CloudName
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    Composed,
    compose,
    configure_auth_env,
)

Provider = Literal["entra", "oidc"]
FINANCE = f"commercial:{CUSTOMER}:catalog:domain:finance"
SALES = f"commercial:{CUSTOMER}:catalog:domain:sales"
CONTROL = customer_control_domain_id("commercial", CUSTOMER)
IDENTITY = "/api/v1/admin/identity"
#: One subject per provider, as the tokens carry it.
OWNER = {"entra": "1f0e2d3c-4b5a-4968-8776-0a1b2c3d4e5f", "oidc": "Synthetic-Owner"}
SECOND = {"entra": "2f0e2d3c-4b5a-4968-8776-0a1b2c3d4e5f", "oidc": "synthetic-second"}


def principal(kind: Provider, subject: str) -> str:
    return PrincipalPseudonymizer(local_dev_pseudonym_key()).principal_id(
        cloud=CloudName.COMMERCIAL,
        customer_id=CUSTOMER,
        tenant_id=TENANT if kind == "entra" else LABEL,
        object_id=subject,
        kind="user",
    )


@dataclass
class Deployment:
    kind: Provider
    clock: FakeClock = field(default_factory=FakeClock)
    policies: InMemoryPolicyRepository = field(default_factory=InMemoryPolicyRepository)
    revocations: InMemoryRevocationStore = field(init=False)
    domains: InMemoryAdminConfigRepository = field(
        default_factory=lambda: InMemoryAdminConfigRepository(cloud="commercial")
    )
    audit_store: InMemoryAuditStore = field(default_factory=InMemoryAuditStore)
    store: Any = field(init=False)
    audit: AuditRepository | None = field(init=False)

    def __post_init__(self) -> None:
        self.revocations = InMemoryRevocationStore(clock=self.clock)
        self.store = InMemoryPolicyAdminRepository(self.policies)
        self.audit = AuditRepository(self.audit_store)

    # -- lifecycle -----------------------------------------------------------------------------

    def compose(self) -> Composed:
        def data(ctx: BuildContext) -> None:
            if self.audit is not None:
                ctx.publish(AUDIT_REPOSITORY, self.audit)
            ctx.ok("audit")

        extra = {"authenticator": make_validator(self.clock)} if self.kind == "entra" else {}
        overrides = CompositionOverrides(
            policy_repository=self.policies,
            revocation_store=self.revocations,
            clock=self.clock,
            backends={
                "policy_admin_repository": self.store,
                "admin_config_repository": self.domains,
            },
            **extra,
        )
        return compose(
            overrides,
            builders=(
                authz_builder.BUILDER,
                BuilderSpec("stub-data", ("audit",), data),
                admin_platform_builder.BUILDER,
                admin_builder.BUILDER,
            ),
            clock=self.clock,
        )

    @contextmanager
    def start(self) -> Iterator[TestClient]:
        with provider(), self.compose().client() as client:
            yield client

    async def register(self, domain_id: str) -> None:
        body = {
            "schema_version": "1.0.0",
            "domain_id": domain_id,
            "display_name": "D",
            "classification": "internal",
            "residency_region": "eastus2",
            "status": "active",
            "is_control_domain": False,
        }
        await DomainAdmin(self.domains, cloud="commercial").create(
            CUSTOMER,
            DomainDefinition.model_validate(body),
            updated_by=principal(self.kind, "3f0e2d3c-4b5a-4968-8776-0a1b2c3d4e5f"),
        )

    # -- people --------------------------------------------------------------------------------

    @property
    def owner(self) -> str:
        return principal(self.kind, OWNER[self.kind])

    @property
    def second(self) -> str:
        return principal(self.kind, SECOND[self.kind])

    def bearer(self, subject: str, **claims: Any) -> dict[str, str]:
        if self.kind == "oidc":
            raw = token(self.clock, subject, **claims)
        else:
            raw = dev_issuer().mint(
                audience=AUDIENCE,
                object_id=subject,
                now=self.clock.now,
                scopes=["access_as_user"],
                **claims,
            )
        return {"Authorization": f"Bearer {raw}"}

    # -- what is stored --------------------------------------------------------------------------

    def rows(self) -> dict[str, PrincipalPolicy]:
        stored = self.policies._principals  # pyright: ignore[reportPrivateUsage]
        return {principal_id: row for (_, principal_id), row in stored.items()}

    def row(self, principal_id: str | None = None) -> PrincipalPolicy | None:
        return self.rows().get(principal_id or self.owner)

    def chains(self) -> dict[str, list[dict[str, Any]]]:
        chains = {chain for (chain, _) in self.audit_store._docs}  # pyright: ignore[reportPrivateUsage]
        return {
            chain: sorted(self.audit_store.raw_documents(chain), key=lambda d: d["sequence"])
            for chain in sorted(chains)
        }

    def rechecker(self) -> PolicyPermissionRechecker:
        """What the executor and the reviewer check use: the policy store and nothing else."""
        return PolicyPermissionRechecker(
            cloud=CloudName.COMMERCIAL,
            policy_repository=self.policies,
            revocation_checker=NoRevocationCheck(),
            clock=lambda: datetime.fromtimestamp(self.clock(), UTC),
        )


def configure(monkeypatch: pytest.MonkeyPatch, kind: Provider, **oidc: str | None) -> None:
    if kind == "oidc":
        oidc_env(monkeypatch, **{"NS_AUTH_OIDC_OWNER_SUBJECT": OWNER["oidc"], **oidc})
        return
    configure_auth_env(monkeypatch)
    owners = {
        "tenant_id": TENANT,
        "audience": AUDIENCE,
        "owners": [{"object_id": OWNER["entra"].upper()}],
    }
    monkeypatch.setenv("NS_AUTH_ROLE_MAPPINGS", json.dumps(owners))
