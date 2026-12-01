"""Harness for the PRP-76 item 2 tests: the catalog API harness plus the version-history router,
an in-memory revision store, and a governance plane whose decider answers a fixed mode."""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from authz.authz_helpers import FINANCE  # pyright: ignore[reportMissingImports]
from catalog_api_helpers import (  # pyright: ignore[reportMissingImports]
    NS,
    PREFIX,
    Api,
    example,
    make_api,
)
from neurosphere_api.catalog import build_router
from neurosphere_api.catalog.dependencies import get_revision_store
from neurosphere_api.catalog.edges import build_router as build_edges_router
from neurosphere_api.catalog.revisions import build_router as build_revisions_router
from neurosphere_api.governance.policy.deps import (
    STATE_ATTRIBUTE,
    GovernancePolicyPlane,
)
from neurosphere_api.runtime.builders.catalog_revisions import install_registration_factory
from neurosphere_core.catalog.revisions import InMemoryRevisionStore, RevisionStore

VERSIONS = f"{PREFIX}/versions"
EDGE_ASSERTIONS = f"{PREFIX}/edge-assertions"

__all__ = [
    "EDGE_ASSERTIONS",
    "VERSIONS",
    "FakeDecider",
    "Registered",
    "agent_version_doc",
    "agent_version_id",
    "install_plane",
    "make_edge_api",
    "make_registered_api",
]


def agent_version_id(name: str) -> str:
    return f"{NS}:foundry:agent_version:{name}"


def agent_version_doc(name: str, domain: str = FINANCE, **patch: Any) -> dict[str, Any]:
    raw = example("agent_version.minimal-and-typical.json")
    raw.update(
        id=agent_version_id(name),
        domain_id=domain,
        lifecycle_status="draft",
        version_label="v1",
    )
    raw.pop("semver", None)
    raw.update(patch)
    return raw


@dataclass
class Registered:
    api: Api
    store: InMemoryRevisionStore | None


def make_registered_api(
    *, store: RevisionStore | str | None = "memory", with_router: bool = True
) -> Registered:
    """The catalog API with the version-history router and a revision store.

    ``store="memory"`` installs an ``InMemoryRevisionStore``; ``None`` leaves revisions
    unconfigured (the service writes none and the history routes answer 503).
    """
    routers = {PREFIX: build_router()}
    if with_router:
        routers[VERSIONS] = build_revisions_router()
    api = make_api(routers=routers)
    chosen: RevisionStore | None = InMemoryRevisionStore() if store == "memory" else store  # type: ignore[assignment]
    api.h.app.dependency_overrides[get_revision_store] = lambda: chosen
    return Registered(api=api, store=chosen if isinstance(chosen, InMemoryRevisionStore) else None)


class FakeDecider:
    """Stands in for ``PolicyDecider``: ``RegistrationCheck`` calls ``invalidate`` then
    ``decide_detail`` and reads the mode, matches, degraded flag, reason codes and effect."""

    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.calls = 0

    def invalidate(self, customer_id: str) -> None:
        return None

    async def decide_detail(self, scope: Any, request: Any, *, now: Any) -> Any:
        self.calls += 1
        response = SimpleNamespace(
            mode=SimpleNamespace(root=self.mode),
            matches=[],
            degraded=False,
            reason_codes=[],
            effect="allow",
        )
        return SimpleNamespace(response=response, bindings=[])


def install_plane(api: Api, decider: FakeDecider) -> None:
    """Install a governance plane whose only live member is the decider."""
    fields: dict[str, Any] = dict.fromkeys(GovernancePolicyPlane.__dataclass_fields__)
    fields.update(decider=decider, backend="memory", exception_max_days=1)
    plane = GovernancePolicyPlane(**fields)  # pyright: ignore[reportArgumentType]
    setattr(api.h.app.state, STATE_ATTRIBUTE, plane)
    install_registration_factory(api.h.app)


def make_edge_api() -> Api:
    """The catalog API with the edge-assertion router mounted beside the entity routes."""
    return make_api(routers={PREFIX: build_router(), EDGE_ASSERTIONS: build_edges_router()})
