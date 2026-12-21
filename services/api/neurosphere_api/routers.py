"""Router registry: the only way modules attach routers to the API application.

``RouterRegistry.register(prefix, router)`` rejects two routers claiming the same prefix.
``create_app`` builds a registry, calls :func:`register_default_routers`, then attaches every
router. Other items add their routers by appending a ``register(registry)`` hook function to
``REGISTERED`` below (PRP-05 item 5 adds the health router here) without editing ``app.py``.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, FastAPI


class RouterRegistry:
    """Collects ``(prefix, router)`` pairs; duplicate prefixes are a startup error."""

    def __init__(self) -> None:
        self._routers: dict[str, APIRouter] = {}
        self._defaults: set[str] = set()

    @staticmethod
    def _normalize(prefix: str) -> str:
        stripped = prefix.strip().rstrip("/")
        if stripped and not stripped.startswith("/"):
            stripped = "/" + stripped
        return stripped

    def freeze_defaults(self) -> None:
        """Mark the current prefixes as defaults that a caller router may replace once."""
        self._defaults = set(self._routers)

    def register(self, prefix: str, router: APIRouter, *, replace_default: bool = False) -> None:
        key = self._normalize(prefix)
        if key in self._routers:
            if not (replace_default and key in self._defaults):
                raise ValueError(f"router prefix already registered: {key or '/'}")
            self._defaults.discard(key)
        self._routers[key] = router

    @property
    def prefixes(self) -> tuple[str, ...]:
        return tuple(self._routers)

    def attach(self, app: FastAPI) -> None:
        for prefix, router in self._routers.items():
            app.include_router(router, prefix=prefix)


RegisterHook = Callable[[RouterRegistry], None]


# Module hooks, each ``def register(registry: RouterRegistry) -> None``. Immutable on purpose.
def _register_health(registry: RouterRegistry) -> None:
    from neurosphere_api.health import register  # local import avoids a circular import

    register(registry)


def _register_audit(registry: RouterRegistry) -> None:
    from neurosphere_api.audit import register
    from neurosphere_api.authz import audit_require_permission, domain_from_chain_id

    register(
        registry, require_permission=audit_require_permission(chain_domain=domain_from_chain_id)
    )


def _register_audit_views(registry: RouterRegistry) -> None:
    from neurosphere_api.audit.router import register_views

    register_views(registry)


def _register_ingest(registry: RouterRegistry) -> None:
    from neurosphere_api.ingest import register

    register(registry)


def _register_deploy_scan(registry: RouterRegistry) -> None:
    from neurosphere_api.deploy.scan import register

    register(registry)


def _register_deploy_plan(registry: RouterRegistry) -> None:
    from neurosphere_api.deploy.plan import register

    register(registry)


def _register_deploy_apply(registry: RouterRegistry) -> None:
    from neurosphere_api.deploy.apply import register

    register(registry)


def _register_catalog(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog import register

    register(registry)


def _register_catalog_approval(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.approval import register

    register(registry)


def _register_catalog_curation(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.curation import register

    register(registry)


def _register_dashboards(registry: RouterRegistry) -> None:
    from neurosphere_api.dashboards import register

    register(registry)


def _register_reconciliation(registry: RouterRegistry) -> None:
    from neurosphere_api.reconciliation import register

    register(registry)


def _register_recommendations(registry: RouterRegistry) -> None:
    from neurosphere_api.recommendations import register

    register(registry)


def _register_evaluation(registry: RouterRegistry) -> None:
    from neurosphere_api.evaluation import register

    register(registry)


def _register_actions(registry: RouterRegistry) -> None:
    from neurosphere_api.actions import register

    register(registry)


def _register_hitl(registry: RouterRegistry) -> None:
    from neurosphere_api.hitl import register

    register(registry)


def _register_realtime(registry: RouterRegistry) -> None:
    from neurosphere_api.realtime import register

    register(registry)


def _register_map(registry: RouterRegistry) -> None:
    from neurosphere_api.map import register

    register(registry)


def _register_replay(registry: RouterRegistry) -> None:
    from neurosphere_api.replay import register

    register(registry)


def _register_copilot(registry: RouterRegistry) -> None:
    from neurosphere_api.copilot import register

    register(registry)


def _register_reports(registry: RouterRegistry) -> None:
    from neurosphere_api.reports import register

    register(registry)


def _register_me(registry: RouterRegistry) -> None:
    from neurosphere_api.me import register

    register(registry)


def _register_workspaces(registry: RouterRegistry) -> None:
    from neurosphere_api.workspaces import register

    register(registry)


def _register_federation(registry: RouterRegistry) -> None:
    from neurosphere_api.federation import register

    register(registry)


def _register_lifecycle(registry: RouterRegistry) -> None:
    from neurosphere_api.lifecycle import register

    register(registry)


def _register_finops(registry: RouterRegistry) -> None:
    from neurosphere_api.finops import register

    register(registry)


def _register_finops_budgets(registry: RouterRegistry) -> None:
    from neurosphere_api.finops.budgets import register

    register(registry)


def _register_mcp_server(registry: RouterRegistry) -> None:
    from neurosphere_api.mcp.server import register

    register(registry)


def _register_mcp_admin(registry: RouterRegistry) -> None:
    from neurosphere_api.mcp.admin import register

    register(registry)


def _register_sandbox(registry: RouterRegistry) -> None:
    from neurosphere_api.sandbox import register

    register(registry)


def _register_gateway(registry: RouterRegistry) -> None:
    from neurosphere_api.gateway import register

    register(registry)


def _register_ui_adapters(registry: RouterRegistry) -> None:
    from neurosphere_api.ui_adapters import register

    register(registry)


def _register_admin(registry: RouterRegistry) -> None:
    from neurosphere_api.admin import register

    register(registry)


def _register_admin_connectors(registry: RouterRegistry) -> None:
    from neurosphere_api.admin.sources.connectors import register

    register(registry)


def _register_admin_producers(registry: RouterRegistry) -> None:
    from neurosphere_api.admin.sources.producers import register

    register(registry)


def _register_admin_coverage(registry: RouterRegistry) -> None:
    from neurosphere_api.admin.sources.coverage import register

    register(registry)


def _register_admin_quarantine(registry: RouterRegistry) -> None:
    from neurosphere_api.admin.quarantine import register

    register(registry)


def _register_admin_platform(registry: RouterRegistry) -> None:
    from neurosphere_api.admin.platform import register

    register(registry)


def _register_admin_system(registry: RouterRegistry) -> None:
    from neurosphere_api.admin.system import register

    register(registry)


def _register_compliance(registry: RouterRegistry) -> None:
    from neurosphere_api.compliance import register

    register(registry)


def _register_agent_match(registry: RouterRegistry) -> None:
    from neurosphere_api.recommendations.match import register

    register(registry)


def _register_catalog_access(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.access import register

    register(registry)


def _register_catalog_access_could(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.access.could import register

    register(registry)


def _register_incidents(registry: RouterRegistry) -> None:
    from neurosphere_api.incidents import register

    register(registry)


def _register_attestation(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.attestation import register

    register(registry)


def _register_incident_tickets(registry: RouterRegistry) -> None:
    from neurosphere_api.incidents.tickets import register

    register(registry)


def _register_risk(registry: RouterRegistry) -> None:
    from neurosphere_api.risk import register

    register(registry)


def _register_safety_records(registry: RouterRegistry) -> None:
    from neurosphere_api.evaluation.safety import register

    register(registry)


def _register_cards(registry: RouterRegistry) -> None:
    from neurosphere_api.cards import register

    register(registry)


def _register_finops_chargeback(registry: RouterRegistry) -> None:
    from neurosphere_api.finops.chargeback import register

    register(registry)


def _register_product_metrics(registry: RouterRegistry) -> None:
    from neurosphere_api.metrics.product import register

    register(registry)


def _register_catalog_revisions(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.revisions import register

    register(registry)


def _register_catalog_undeclared(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.undeclared import register

    register(registry)


def _register_catalog_edges(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.edges import register

    register(registry)


def _register_agent_identity(registry: RouterRegistry) -> None:
    from neurosphere_api.agent_identity import register

    register(registry)


def _register_sources_status(registry: RouterRegistry) -> None:
    from neurosphere_api.sources_status import register

    register(registry)


def _register_admin_capture(registry: RouterRegistry) -> None:
    from neurosphere_api.admin.capture import register

    register(registry)


def _register_governance_policy(registry: RouterRegistry) -> None:
    from neurosphere_api.governance.policy import register

    register(registry)


def _register_governance_trail(registry: RouterRegistry) -> None:
    from neurosphere_api.governance.trail import register

    register(registry)


def _register_governance_gateway_enforcement(registry: RouterRegistry) -> None:
    from neurosphere_api.governance.enforcement.gateway import register

    register(registry)


def _register_governance_tool_guard(registry: RouterRegistry) -> None:
    from neurosphere_api.governance.enforcement.tools.router import register

    register(registry)


def _register_governance_decide(registry: RouterRegistry) -> None:
    from neurosphere_api.governance.decide.router import register

    register(registry)


def _register_governance_checks(registry: RouterRegistry) -> None:
    from neurosphere_api.governance.checks.router import register

    register(registry)


def _register_catalog_identity(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.identity import register

    register(registry)


def _register_catalog_labels(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.labels import register

    register(registry)


def _register_catalog_lineage_export(registry: RouterRegistry) -> None:
    from neurosphere_api.catalog.lineage_export import register

    register(registry)


def _register_notifications_admin(registry: RouterRegistry) -> None:
    from neurosphere_api.notifications import register

    register(registry)


def _register_interactions(registry: RouterRegistry) -> None:
    from neurosphere_api.interactions import register

    register(registry)


REGISTERED: tuple[RegisterHook, ...] = (
    _register_health,
    _register_audit,
    _register_audit_views,
    _register_ingest,
    _register_deploy_scan,
    _register_deploy_plan,
    _register_deploy_apply,
    _register_catalog,
    _register_catalog_curation,
    _register_catalog_approval,
    _register_dashboards,
    _register_reconciliation,
    _register_recommendations,
    _register_evaluation,
    _register_actions,
    _register_hitl,
    _register_realtime,
    _register_map,
    _register_replay,
    _register_copilot,
    _register_reports,
    _register_me,
    _register_workspaces,
    _register_federation,
    _register_lifecycle,
    _register_finops,
    _register_mcp_server,
    _register_mcp_admin,
    _register_sandbox,
    _register_gateway,
    _register_ui_adapters,
    _register_admin,
    _register_admin_connectors,
    _register_admin_producers,
    _register_admin_coverage,
    _register_admin_quarantine,
    _register_admin_platform,
    _register_admin_system,
    _register_compliance,
    _register_agent_match,
    _register_catalog_access,
    _register_catalog_revisions,
    _register_catalog_undeclared,
    _register_catalog_edges,
    _register_sources_status,
    _register_agent_identity,
    _register_admin_capture,
    _register_governance_policy,
    _register_governance_trail,
    _register_governance_gateway_enforcement,
    _register_governance_tool_guard,
    _register_notifications_admin,
    _register_interactions,
    _register_finops_budgets,
    _register_governance_decide,
    _register_catalog_identity,
    _register_catalog_labels,
    _register_catalog_lineage_export,
    _register_catalog_access_could,
    _register_risk,
    _register_incidents,
    _register_attestation,
    _register_governance_checks,
    _register_incident_tickets,
    _register_safety_records,
    _register_cards,
    _register_finops_chargeback,
    _register_product_metrics,
)


def register_default_routers(registry: RouterRegistry) -> None:
    for hook in REGISTERED:
        hook(registry)
