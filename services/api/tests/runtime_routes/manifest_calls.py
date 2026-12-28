"""The API calls behind every page of ``frontend/src/app/route-manifest.json`` (PRP-29 item 11).

One source of truth for two suites: the CI-safe in-memory suite (``test_manifest_routes_serve.py``)
and the emulator suite (``tests/integration/real_stack/test_manifest_routes.py``, which loads this
file by path). Each entry is derived from the frontend api modules (``frontend/src/features/*/
hooks.ts``, ``paths.ts``, ``overview/data.ts``, ``app/domain.tsx``); the route list is checked
against the manifest by a test, so a new page cannot be added without its calls.

Only the GETs a page issues while rendering are listed (mutations need a user action). Two kinds
of call are out of scope here and listed in :data:`NOT_COVERED_OVER_HTTP`.

Path templates use ``{domain}`` (a readable domain id) and ``{<name>}`` placeholders filled from an
earlier call's response through ``capture`` (the id a list page links to, exactly what the page's
detail route is opened with).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final

__all__ = [
    "COPILOT_ROUTES_503",
    "DOMAINS_CALL",
    "MANIFEST_CALLS",
    "NOT_COVERED_OVER_HTTP",
    "ApiCall",
]

#: Pointer into a JSON body: dict keys and list indexes, e.g. ``("items", 0, "id")``.
Pointer = tuple[str | int, ...]


@dataclass(frozen=True, slots=True)
class ApiCall:
    """One ``GET`` a page makes. ``path`` may hold ``{domain}`` and captured-id placeholders."""

    path: str
    query: tuple[tuple[str, str], ...] = ()
    #: ``name -> pointer``: values to take from this response for later calls of the same route.
    capture: tuple[tuple[str, Pointer], ...] = ()
    #: The body field that must be a non-empty list/object for "the page has data" (real stack).
    non_empty: str | None = None
    #: Placeholders this call needs (filled from earlier captures); a call whose placeholder has no
    #: captured value is skipped by the real-stack suite and requested with ``unknown`` in CI.
    needs: tuple[str, ...] = field(default=())
    #: Persona slug (``sandbox/stack/personas.json``) the real-stack suite requests as; reports are
    #: private to their owner (the seed owns them as ``analyst``), so a human operator lists none.
    as_persona: str | None = None


def q(**params: str | int) -> tuple[tuple[str, str], ...]:
    return tuple((k, str(v)) for k, v in params.items())


DOMAINS_CALL: Final = ApiCall("/api/v1/me/domains", non_empty="items")

_SHELL: Final = (DOMAINS_CALL,)

_COST: Final = "/api/v1/dashboards/domains/{domain}/cost"
_RISK_SYSTEMS: Final = "/api/v1/risk/domains/{domain}/systems"
_INCIDENTS: Final = "/api/v1/incidents"
_ATTEST: Final = "/api/v1/catalog/attestations/domains/{domain}"
_REVIEW: Final = "/api/v1/review/domains/{domain}/items"
_INTENTS: Final = "/api/v1/actions/domains/{domain}/intents"
_VIEWPORT: Final = "/api/v1/map/domains/{domain}/viewport"
_REPORTS: Final = "/api/v1/reports/domains/{domain}/reports"
_EMERGENCY: Final = ApiCall("/api/v1/actions/emergency-disable")


def _dashboard(metric: str) -> tuple[ApiCall, ...]:
    return (
        *_SHELL,
        ApiCall(
            f"/api/v1/dashboards/domains/{{domain}}/{metric}",
            q(days=30, grain="day"),
            non_empty="series",
        ),
    )


def _workspace(role: str) -> tuple[ApiCall, ...]:
    return (*_SHELL, ApiCall(f"/api/v1/workspaces/{role}"))


#: Route -> the calls its page makes (shell calls included). Keys equal the manifest exactly.
MANIFEST_CALLS: Final[dict[str, tuple[ApiCall, ...]]] = {
    "/": (
        *_SHELL,
        ApiCall(_COST, q(days=1), non_empty="series"),
        ApiCall(_REVIEW, q(state="pending")),
        ApiCall(_INTENTS, q(state="awaiting_confirmation")),
        ApiCall(_INTENTS, q(state="awaiting_approval")),
        ApiCall(_VIEWPORT, q(node_budget=1), non_empty="coverage"),
        ApiCall(_REPORTS, q(limit=5), as_persona="analyst"),
    ),
    "/actions": (
        *_SHELL,
        ApiCall(_INTENTS, q(limit=25), non_empty="items"),
        _EMERGENCY,
    ),
    "/actions/detail": (
        *_SHELL,
        ApiCall(
            _INTENTS,
            q(limit=25),
            capture=(("intent_id", ("items", 0, "intent", "intent_id")),),
            non_empty="items",
        ),
        ApiCall(_INTENTS + "/{intent_id}", needs=("intent_id",), non_empty="intent"),
        _EMERGENCY,
    ),
    "/actions/propose": (*_SHELL, _EMERGENCY),
    # PRP-34 item 8: the gateways page lists the domain's registered gateways; the catalog
    # publication page lists Grants and MCP servers. Neither is seeded in the stack, so no
    # ``non_empty`` is asserted.
    "/catalog/publication": (
        *_SHELL,
        ApiCall("/api/v1/catalog/entities", q(entity_type="grant")),
        ApiCall("/api/v1/catalog/entities", q(entity_type="mcp_server")),
    ),
    "/gateways": (*_SHELL, ApiCall("/api/v1/gateways/domains/{domain}/gateways")),
    # PRP-33 item 7: the detail page reads one gateway and its inventory by id. No gateway is
    # seeded in the stack, so only the list the page links from is called here; the detail and
    # inventory endpoints are covered by services/api/tests/gateway_api.
    "/gateways/detail": (*_SHELL, ApiCall("/api/v1/gateways/domains/{domain}/gateways")),
    "/dashboards/cost": _dashboard("cost"),
    "/dashboards/coverage": _dashboard("coverage"),
    "/dashboards/latency": _dashboard("latency"),
    "/map": (*_SHELL, ApiCall(_VIEWPORT, q(node_budget=2000), non_empty="nodes")),
    "/map/table": (*_SHELL, ApiCall(_VIEWPORT, non_empty="nodes")),
    "/mcp-admin": (
        *_SHELL,
        ApiCall("/api/v1/mcp/admin/servers", q(limit=25), non_empty="items"),
    ),
    "/mcp-admin/server": (
        *_SHELL,
        ApiCall(
            "/api/v1/mcp/admin/servers",
            q(limit=25),
            capture=(("server_id", ("items", 0, "id")),),
            non_empty="items",
        ),
        ApiCall("/api/v1/mcp/admin/servers/{server_id}", needs=("server_id",), non_empty="id"),
        ApiCall(
            "/api/v1/mcp/admin/servers/{server_id}/tools",
            needs=("server_id",),
            non_empty="server_id",
        ),
    ),
    "/quality": (
        *_SHELL,
        ApiCall("/api/v1/evaluation/domains/{domain}/quality", non_empty="coverage"),
    ),
    "/recommendations": (
        *_SHELL,
        ApiCall("/api/v1/recommendations/domains/{domain}", q(limit=25), non_empty="items"),
    ),
    "/recommendations/detail": (
        *_SHELL,
        ApiCall(
            "/api/v1/recommendations/domains/{domain}",
            q(limit=25),
            capture=(("recommendation_id", ("items", 0, "recommendation_id")),),
            non_empty="items",
        ),
        ApiCall(
            "/api/v1/recommendations/domains/{domain}/items/{recommendation_id}",
            needs=("recommendation_id",),
            non_empty="recommendation",
        ),
    ),
    "/recommendations/find": (
        *_SHELL,
        ApiCall("/api/v1/recommendations/domains/{domain}/match/metrics"),
    ),
    "/reconciliation": (
        *_SHELL,
        ApiCall("/api/v1/reconciliation/domains/{domain}", q(days=30)),
    ),
    "/replay/traces": (
        *_SHELL,
        ApiCall(
            "/api/v1/replay/domains/{domain}/traces",
            q(page_size=25),
            capture=(("trace_id", ("items", 0, "trace_id")),),
            non_empty="items",
        ),
        ApiCall(
            "/api/v1/replay/domains/{domain}/traces/{trace_id}",
            needs=("trace_id",),
            non_empty="spans",
        ),
    ),
    # PRP-104 item 6: the interaction explorer lists GET /api/v1/domains/{domain}/interactions
    # (page_size=25) on render. It is not listed: content capture is opt-in, so the composed app
    # and the compose stack have no explorer and the route answers 503
    # interaction_explorer_unconfigured by design (not an unwired builder). The call is covered by
    # services/api/tests/interaction_explorer_api and the page's mock-API tests; the real-stack
    # browser suite expects the 503 (frontend/tests/real-stack/routes.spec.ts).
    "/interactions": _SHELL,
    "/reports": (
        *_SHELL,
        ApiCall(_REPORTS, q(limit=25), non_empty="items", as_persona="analyst"),
    ),
    "/reports/view": (
        *_SHELL,
        ApiCall(
            _REPORTS,
            q(limit=25),
            capture=(("report_id", ("items", 0, "id")),),
            non_empty="items",
            as_persona="analyst",
        ),
        ApiCall(
            _REPORTS + "/{report_id}",
            needs=("report_id",),
            non_empty="id",
            as_persona="analyst",
        ),
    ),
    "/review": (*_SHELL, ApiCall(_REVIEW, q(limit=25), non_empty="items")),
    "/review/item": (
        *_SHELL,
        ApiCall(
            _REVIEW,
            q(limit=25),
            capture=(("item_id", ("items", 0, "item_id")),),
            non_empty="items",
        ),
        ApiCall(_REVIEW + "/{item_id}", needs=("item_id",), non_empty="item_id"),
    ),
    "/sandbox": (*_SHELL, ApiCall("/api/v1/sandbox/status")),
    # PRP-127: the AI system register (frontend/src/features/risk/data.ts). The list answers 200
    # ``available: false`` when the register is off; the detail page opens the first system.
    "/risk": (*_SHELL, ApiCall(_RISK_SYSTEMS, q(limit=200))),
    "/risk/system": (
        *_SHELL,
        ApiCall(
            _RISK_SYSTEMS, q(limit=200), capture=(("system_id", ("items", 0, "ai_system_id")),)
        ),
        ApiCall(_RISK_SYSTEMS + "/{system_id}", needs=("system_id",)),
        ApiCall(_RISK_SYSTEMS + "/{system_id}/determinations", needs=("system_id",)),
        ApiCall(_RISK_SYSTEMS + "/{system_id}/assessments", needs=("system_id",)),
        ApiCall("/api/v1/risk/questionnaires/ai-use-v1"),
    ),
    # PRP-132: incidents (frontend/src/features/incidents/data.ts). The list answers 200
    # ``available: false`` when incidents are off; the detail opens the newest incident.
    "/incidents": (*_SHELL, ApiCall(_INCIDENTS, q(limit=200))),
    "/incidents/detail": (
        *_SHELL,
        ApiCall(_INCIDENTS, q(limit=200), capture=(("incident_id", ("items", 0, "incident_id")),)),
        ApiCall(_INCIDENTS + "/{incident_id}", needs=("incident_id",)),
    ),
    "/incidents/rules": (*_SHELL, ApiCall("/api/v1/admin/alert-rules")),
    # PRP-131: the card page opens on a form; a card needs a subject id the operator enters, so the
    # page issues no card read on render.
    "/cards": (*_SHELL,),
    # PRP-130: attestations (frontend/src/features/attestation/data.ts). The lists answer 200
    # ``available: false`` when attestations are off; the detail opens the newest campaign.
    "/attestations": (*_SHELL, ApiCall(_ATTEST + "/obligations", q(mine="true", limit=200))),
    "/attestations/campaigns": (*_SHELL, ApiCall(_ATTEST + "/campaigns", q(limit=200))),
    "/attestations/campaigns/detail": (
        *_SHELL,
        ApiCall(
            _ATTEST + "/campaigns",
            q(limit=200),
            capture=(("campaign_id", ("items", 0, "campaign_id")),),
        ),
        ApiCall(_ATTEST + "/campaigns/{campaign_id}", needs=("campaign_id",)),
        ApiCall(_ATTEST + "/obligations", q(limit=200)),
    ),
    # PRP-31: the missing UI surfaces. Mutations (decisions, deprecate, recertify, stale-agent
    # confirm, emergency disable) need a user action and are not listed. The edge page and the
    # stale-agents page issue no GET on render: the edge id arrives in the URL and the dry run is
    # a POST.
    "/admin/execution-control": (*_SHELL, _EMERGENCY),
    # PRP-53: the admin console. The seeded stack may hold no principal or domain beyond the
    # operator's own, so these rows do not require data (no ``non_empty``). Writes need a user
    # action and are not listed. The customer-wide audit views (/audit/denials, /audit/siem/status)
    # need audit.read on the control domain, which this suite's operator does not hold; they are
    # covered by the audit API suites and the console's mock-API tests, not listed here.
    "/admin/audit": (
        *_SHELL,
        ApiCall(
            "/api/v1/audit/search",
            q(since="2026-01-01T00:00:00Z", until="2026-01-08T00:00:00Z", page_size=25),
        ),
    ),
    "/admin/domains": (
        *_SHELL,
        ApiCall("/api/v1/admin/platform/domains", q(include_retired="false", limit=200)),
    ),
    "/admin/identity": (
        *_SHELL,
        ApiCall("/api/v1/admin/identity/principals", q(limit=25)),
        # PRP-138: the role mapping and own-access panels on the principals page.
        ApiCall("/api/v1/admin/identity/role-mapping"),
        ApiCall("/api/v1/admin/identity/claim-mapped-principals"),
        ApiCall("/api/v1/me/access"),
    ),
    "/admin/identity/principal": (
        *_SHELL,
        ApiCall(
            "/api/v1/admin/identity/principals",
            q(limit=25),
            capture=(("principal_id", ("items", 0, "principal", "principal_id")),),
        ),
        ApiCall("/api/v1/admin/identity/principals/{principal_id}", needs=("principal_id",)),
    ),
    "/admin/system": (
        *_SHELL,
        ApiCall("/api/v1/admin/system/status"),
        ApiCall("/api/v1/admin/system/checklist"),
        ApiCall("/api/v1/admin/system/settings"),
    ),
    # PRP-57: the admin console, data sources, pricing and feature settings. No row requires data
    # (a fresh stack has none); writes need a user action and are not listed.
    # The producers list is not listed: the composed test app has no producer store and the route
    # answers 503 admin_producers_unconfigured there (a backend wiring gap, not the page's). The
    # page's own call is covered by the mock-API tests until the composed stack serves it.
    "/admin/sources/producers": _SHELL,
    "/admin/sources/connectors": (
        *_SHELL,
        ApiCall("/api/v1/admin/sources/connectors", q(include_retired="false", limit=200)),
    ),
    # PRP-117 item 6: the estate coverage rows (customer-level config.manage).
    "/admin/sources/coverage": (*_SHELL, ApiCall("/api/v1/admin/sources/coverage")),
    # PRP-120 item 6: the customer labels page reads the status, the mappings and the unmapped
    # labels of the selected domain.
    "/admin/labels": (
        *_SHELL,
        ApiCall("/api/v1/catalog/labels/domains/{domain}/status"),
        ApiCall("/api/v1/catalog/labels/domains/{domain}/mappings"),
        ApiCall("/api/v1/catalog/labels/domains/{domain}/unmapped"),
    ),
    # PRP-83 item 5: holds, data-subject requests, worker status and the residency card.
    "/admin/lifecycle": (
        *_SHELL,
        ApiCall("/api/v1/lifecycle/status"),
        ApiCall("/api/v1/lifecycle/holds"),
        ApiCall("/api/v1/lifecycle/requests"),
        ApiCall("/api/v1/admin/platform/residency"),
    ),
    "/admin/gateways": _SHELL,
    "/admin/catalog-import": _SHELL,
    "/admin/pricing": (
        *_SHELL,
        ApiCall("/api/v1/admin/platform/price-sheets"),
        ApiCall("/api/v1/admin/platform/budgets", q(include_retired="false", limit=200)),
    ),
    "/admin/features": (
        *_SHELL,
        *(
            ApiCall(f"/api/v1/admin/system/settings/{key}")
            for key in ("copilot", "judge", "search", "scan", "mcp_server", "write_targets")
        ),
    ),
    "/admin/review-policy": (*_SHELL, ApiCall("/api/v1/admin/platform/review-policy")),
    # PRP-103 item 5: read-only capture status and policies (customer-level config.manage). A
    # fresh stack has capture off and no policy, so no row requires data. The policy detail is
    # read when the user opens it, not on render.
    "/admin/capture": (
        *_SHELL,
        ApiCall("/api/v1/admin/interactions/capture-status"),
        ApiCall("/api/v1/admin/interactions/capture-policies", q(limit=200)),
    ),
    # PRP-107 item 7: notification channels, subscriptions and the delivery list (customer-level
    # config.manage). A fresh stack has no channel, subscription or delivery, so no row needs data.
    "/admin/notifications": (
        *_SHELL,
        ApiCall("/api/v1/admin/notifications/channel-kinds"),
        ApiCall("/api/v1/admin/notifications/channels"),
        ApiCall("/api/v1/admin/notifications/subscriptions"),
        ApiCall("/api/v1/admin/notifications/deliveries", q(limit=100)),
    ),
    # PRP-79 item 4: the first page of quarantine records (customer-level config.manage). The record
    # detail is read when the user opens a row, not on render.
    "/admin/quarantine": (
        *_SHELL,
        ApiCall("/api/v1/admin/quarantine", q(limit=50)),
    ),
    "/audit": (
        *_SHELL,
        ApiCall("/api/v1/audit/domains"),
        ApiCall("/api/v1/audit/domains/{domain}/records", q(page_size=50)),
    ),
    "/compliance": (
        *_SHELL,
        ApiCall("/api/v1/audit/domains"),
        ApiCall("/api/v1/compliance/frameworks"),
        ApiCall(
            "/api/v1/compliance/domains/{domain}/bundle",
            q(framework_id="hipaa_technical_safeguards"),
        ),
    ),
    "/compliance/control": _SHELL,
    # PRP-106 item 5: the policy pages list GET /api/v1/governance/policy/domains/{domain}/
    # {policies,violations,exceptions} (limit=25) and /status on render. They are not listed: the
    # in-memory composed app has no Cosmos, so the engine is disabled there and every call answers
    # 503 by design (same reason as /interactions). A stack with Cosmos answers 200 with empty
    # lists; the calls are covered by the page and mock-API tests and the real-stack browser
    # suite. The detail routes also need an id taken from a list row.
    "/governance/policies": _SHELL,
    "/governance/policy": _SHELL,
    "/governance/policy/edit": _SHELL,
    "/governance/violations": _SHELL,
    "/governance/violation": _SHELL,
    "/governance/exceptions": _SHELL,
    # PRP-112 item 6: the bindings list reads the gateway enforcement routes; nothing is seeded,
    # so the page shows its empty or forbidden state like the policy lists.
    "/governance/enforcement": _SHELL,
    # PRP-109 item 3: the trail page reads GET /api/v1/governance/trail?violation_id=<uuid> only
    # when the URL carries an id; the manifest sample has none, so the page makes no call. The
    # route is covered by its own route tests (services/api/tests/governance_trail) and the page,
    # mock-API and browser tests.
    "/governance/trail": _SHELL,
    # PRP-76: the explorer renders the completeness tile; the undeclared page lists telemetry
    # drafts and shows the same tile. Both routes read the catalog repository only (the revision
    # store is needed by the History tab, which loads on click), so neither may answer 503.
    "/catalog": (
        *_SHELL,
        ApiCall("/api/v1/catalog/domains/{domain}/entities", q(page_size=50)),
        ApiCall("/api/v1/catalog/completeness"),
    ),
    # PRP-73: the data access page loads the asset picker and the region groups on render; the
    # query and dependents routes are POSTs issued on submit (covered by catalog_access_api).
    "/catalog/access": (
        *_SHELL,
        ApiCall("/api/v1/catalog/domains/{domain}/entities", q(entity_type="grounding_source")),
        ApiCall("/api/v1/catalog/access/region-groups"),
    ),
    "/catalog/edge": _SHELL,
    "/catalog/entity": (
        *_SHELL,
        ApiCall(
            "/api/v1/catalog/domains/{domain}/entities",
            q(page_size=50),
            capture=(("entity_id", ("items", 0, "id")),),
        ),
        ApiCall("/api/v1/catalog/entities/{entity_id}", needs=("entity_id",)),
    ),
    "/catalog/recertifications": (
        *_SHELL,
        ApiCall("/api/v1/catalog/recertifications", q(within_days=30, page_size=50)),
    ),
    "/catalog/review-queue": (
        *_SHELL,
        ApiCall("/api/v1/catalog/curation/review-queue", q(limit=50)),
    ),
    "/catalog/stale-agents": _SHELL,
    "/catalog/undeclared": (
        *_SHELL,
        ApiCall("/api/v1/catalog/undeclared-agents"),
        ApiCall("/api/v1/catalog/completeness"),
    ),
    "/deploy": _SHELL,
    "/deploy/capabilities": (
        *_SHELL,
        ApiCall("/api/v1/capabilities", q(cloud="commercial")),
    ),
    "/evaluations": (
        *_SHELL,
        ApiCall("/api/v1/evaluation/domains/{domain}/results", q(limit=50)),
    ),
    "/federation": (*_SHELL, ApiCall("/api/v1/federation/summary", q(days=30))),
    "/finops/forecast": (
        *_SHELL,
        ApiCall(
            "/api/v1/finops/domains/{domain}/forecast",
            q(history_days=30, horizon_days=30, currency="USD"),
        ),
    ),
    # PRP-134: the chargeback page (frontend/src/features/finops/chargeback/data.ts) reads the
    # cost-center report of the selected domain; the export is a user action, not a render call.
    "/finops/chargeback": (
        *_SHELL,
        ApiCall(
            "/api/v1/finops/chargeback/domains/{domain}/cost-centers",
            q(**{"from": "2026-11-22", "to": "2026-12-21"}, currency="USD", mode="showback"),
        ),
    ),
    # PRP-134: the product metrics page reads the domain blocks; the customer-level usage call is
    # made only when the caller holds config.manage, so it is not a render call of every persona.
    "/metrics/product": (
        *_SHELL,
        ApiCall("/api/v1/metrics/product/domains/{domain}"),
    ),
    "/workspaces/admin": _workspace("admin"),
    "/workspaces/analyst": _workspace("analyst"),
    "/workspaces/auditor": _workspace("auditor"),
    "/workspaces/steward": _workspace("steward"),
    "/workspaces/viewer": _workspace("viewer"),
}

#: The copilot dock is in the shell of every page but only calls the API when a user sends a
#: message (``POST /api/v1/copilot/conversations/...``); with ``NS_COPILOT_MODE=disabled`` (the
#: compose default) those answer 503 ``copilot_unconfigured``. Expected, and listed here.
COPILOT_ROUTES_503: Final = ("/api/v1/copilot/conversations",)

#: Not requested over plain HTTP by these suites.
NOT_COVERED_OVER_HTTP: Final[dict[str, str]] = {
    "/api/v1/realtime/ws": "WebSocket (map live deltas); covered by the realtime suites",
    "POST /api/v1/copilot/conversations": "a user action, not a render-time call",
    "POST /api/v1/recommendations/domains/{domain}/match": "a user action (the task is typed)",
}
