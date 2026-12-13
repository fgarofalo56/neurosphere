"""Vendor-neutral defaults of the API seam, for a target whose adapters leave a port open.

The audit search Protocol lives in this service, which an adapter package must not import. A
target that registers the core ``audit_store`` but no ``api_audit_search_store`` of its own
therefore gets :class:`~neurosphere_api.audit.search_store.RepositoryAuditSearchStore` over that
audit store. Azure is never passed here: it registers its own search store.

A target with no adapter stays empty: there is nothing to build a default over. The factory
imports the audit modules on first use, so selecting backends does not load them.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Final, cast

from neurosphere_core.platform.registry import BackendContext, PortName

from neurosphere_api.runtime.backends.ports import ApiPortName
from neurosphere_api.runtime.backends.table import ApiBackendRegistry

if TYPE_CHECKING:
    from neurosphere_core.audit.store import AuditStore
    from neurosphere_core.platform.target import DeploymentTarget

__all__ = ["register_neutral_defaults"]

#: What the data builder passes to ``api_audit_search_store`` (as on Azure).
_SEARCH_OPTIONS: Final = ("container",)
#: No cap. The store stops at its ``max_scan`` without a signal and every page starts again at the
#: tail, so a cap drops the older matches of a longer chain from search and from an export that
#: still says it is complete. The ``since`` filter, which every caller sets, ends the scan.
_MAX_SCAN: Final = sys.maxsize


def _options(ctx: BackendContext) -> Mapping[str, Any]:
    options: Mapping[str, Any] = getattr(ctx, "options", {})
    for key in sorted(options):
        if key not in _SEARCH_OPTIONS:
            raise TypeError(
                f"unknown option {key!r} for audit_search_store; allowed: {list(_SEARCH_OPTIONS)}"
            )
    return options


def register_neutral_defaults(registry: ApiBackendRegistry, target: DeploymentTarget) -> None:
    """Fill the open API-local ports of ``target`` that a core port can serve."""
    backends = registry.for_target(target)
    search = cast(PortName, ApiPortName.audit_search_store)
    if backends.supports(search) or not backends.supports(PortName.audit_store):
        return

    def audit_search_store(ctx: BackendContext) -> object:
        from neurosphere_core.audit import AuditRepository

        from neurosphere_api.audit.search_store import RepositoryAuditSearchStore

        # ``container`` goes on to the audit store, which refuses a name that is not its own.
        _options(ctx)
        store = cast("AuditStore", backends.create(PortName.audit_store, ctx))
        return RepositoryAuditSearchStore(AuditRepository(store), max_scan=_MAX_SCAN)

    registry.register(target, ApiPortName.audit_search_store, audit_search_store)
