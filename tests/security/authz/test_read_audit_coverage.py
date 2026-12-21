"""PRP-83 item 3: every read route decides about the allowed-read audit.

The test enumerates the live route table of the factory app (every registered router, at its full
path, versioned and deprecated alias alike). A route that holds a read permission (``data.read``,
``evidence.read``, ``data.export``, ``audit.read``) must either depend on ``audited_read`` or sit
in :data:`READ_AUDIT_EXEMPT` with a reason. A new read route therefore fails here until its author
decides. Entries are keyed by method and path without the ``/api/v1`` prefix, so a versioned route
and its deprecated alias share one entry. Stale entries (no such route) fail too.
"""

from __future__ import annotations

import re
from typing import Any, Final

import pytest
from fastapi.dependencies.models import Dependant
from fastapi.routing import iter_route_contexts
from neurosphere_api.app import create_app
from neurosphere_api.authz.routes import _permissions  # pyright: ignore[reportPrivateUsage]
from neurosphere_core.cloud import Settings

READ_PERMISSIONS: Final = frozenset({"data.read", "evidence.read", "data.export", "audit.read"})
_VERSION_PREFIX: Final = re.compile(r"^/api/v1(?=/)")
#: ``audited_read`` builds its dependency as a closure with this qualified-name prefix.
_AUDITED_QUALNAME: Final = "audited_read.<locals>"

#: reason groups (the entry's reason must start with one of these, then a short explanation)
FOLLOW_UP: Final = "follow-up"
NOT_TENANT_DATA: Final = "not tenant data"
AUDITED_ELSEWHERE: Final = "audited elsewhere"
MUTATION: Final = "mutation"

READ_AUDIT_EXEMPT: Final[dict[tuple[str, str], str]] = {}


def _exempt(group: str, why: str, *routes: tuple[str, str]) -> None:
    for route in routes:
        assert route not in READ_AUDIT_EXEMPT, route
        suffix = " (tracked in issue 659)" if group == FOLLOW_UP else ""
        READ_AUDIT_EXEMPT[route] = f"{group}: {why}{suffix}"


# --- routes that are not reads of tenant data, or are audited on another path -----------------
_exempt(
    NOT_TENANT_DATA,
    "caller's own permissions or deployment status, no tenant records returned",
    ("GET", "/capabilities"),
    ("GET", "/me/domains"),
    ("GET", "/sources/status"),
    ("GET", "/sandbox/status"),
    ("GET", "/sandbox/entities"),
    ("GET", "/copilot/status"),
    ("GET", "/audit/siem/status"),
    ("GET", "/compliance/frameworks"),
    ("GET", "/compliance/frameworks/{framework_id}"),
    ("GET", "/catalog/access/region-groups"),
    ("GET", "/actions/emergency-disable"),
)
_exempt(
    AUDITED_ELSEWHERE,
    "the caller's own copilot conversation state; the tool reads the copilot performs on tenant "
    "data append read-audit records in copilot/tooling",
    ("POST", "/copilot/conversations"),
    ("GET", "/copilot/conversations"),
    ("GET", "/copilot/conversations/{conversation_id}"),
    ("DELETE", "/copilot/conversations/{conversation_id}"),
    ("POST", "/copilot/conversations/{conversation_id}/messages"),
)
_exempt(
    AUDITED_ELSEWHERE,
    "the report service appends its own report.run record, allowed or denied (PRP-19)",
    ("POST", "/reports/domains/{domain_id}/reports/{report_id}/run"),
)
_exempt(
    AUDITED_ELSEWHERE,
    "governance trail read appends its own ReadAudit record (governance.trail_read)",
    ("GET", "/governance/trail"),
)
_exempt(
    MUTATION,
    "writes (decision, attestation, assignment, match feedback) audited by their own "
    "before and after records; data.read only gates visibility",
    ("POST", "/catalog/attestations/domains/{domain}/obligations/{attestation_id}/attest"),
    ("POST", "/review/domains/{domain}/items/{item_id}/assignment"),
    ("POST", "/review/domains/{domain}/items/{item_id}/decisions"),
    ("POST", "/recommendations/domains/{domain}/match/feedback"),
)
_exempt(
    "realtime",
    "WebSocket: the gateway authenticates the handshake and checks data.read per domain",
    ("WS", "/realtime/ws"),
)
# --- read routes outside PRP-83's named set; one follow-up issue tracks them ------------------
_exempt(
    FOLLOW_UP,
    "audit trail viewer; an allowed-read record for viewing the trail is not built",
    ("GET", "/audit/chains/{chain_id}/records"),
    ("GET", "/audit/chains/{chain_id}/verify"),
    ("GET", "/audit/denials"),
    ("GET", "/audit/domains"),
    ("GET", "/audit/domains/{domain}/records"),
    ("GET", "/audit/domains/{domain}/verify"),
    ("GET", "/audit/search"),
)
_exempt(
    FOLLOW_UP,
    "catalog UI-adapter and curation reads outside catalog/router.py",
    ("GET", "/catalog/approvals/domains/{domain}/agent-versions/{entity_id:path}"),
    ("GET", "/catalog/approvals/domains/{domain}/pending"),
    ("GET", "/catalog/curation/edges/{edge_id:path}"),
    ("GET", "/catalog/curation/edges/{edge_id:path}/observations"),
    ("GET", "/catalog/curation/edges/{edge_id:path}/overrides"),
    ("GET", "/catalog/domains/{domain}/curation/edges/{edge_id:path}"),
    ("GET", "/catalog/domains/{domain}/entities"),
    ("GET", "/catalog/domains/{domain}/export"),
    ("GET", "/catalog/mcp-servers/{entity_id:path}/publication"),
)
_exempt(
    FOLLOW_UP,
    "domain-scoped reads of the evaluation, finops, gateway, recommendation, reconciliation, "
    "review, federation, action-intent and alias modules",
    ("GET", "/actions/domains/{domain}/intents"),
    ("GET", "/actions/domains/{domain}/intents/{intent_id}"),
    ("GET", "/agent-identity/domains/{domain}/aliases"),
    ("GET", "/evaluation/domains/{domain}/calibration-samples"),
    ("GET", "/evaluation/domains/{domain}/quality"),
    ("GET", "/evaluation/domains/{domain}/results"),
    ("GET", "/federation/cell-summary"),
    ("GET", "/federation/summary"),
    ("GET", "/finops/budgets"),
    ("GET", "/finops/budgets/{budget_id}/status"),
    ("GET", "/finops/domains/{domain}/forecast"),
    ("GET", "/gateways/domains/{domain}/gateways"),
    ("GET", "/gateways/domains/{domain}/gateways/{gateway_id}"),
    ("GET", "/gateways/domains/{domain}/gateways/{gateway_id}/inventory"),
    ("GET", "/recommendations/domains/{domain}"),
    ("GET", "/recommendations/domains/{domain}/items/{recommendation_id:path}"),
    ("POST", "/recommendations/domains/{domain}/match"),
    ("GET", "/recommendations/domains/{domain}/match/metrics"),
    ("GET", "/reconciliation/domains/{domain}"),
    ("GET", "/review/domains/{domain}/items"),
    ("GET", "/review/domains/{domain}/items/{item_id}"),
)

#: Routes this PRP made audited; the test pins them so a later edit cannot silently drop one.
PRP_83_AUDITED: Final[dict[tuple[str, str], str]] = {
    ("GET", "/catalog/entities"): "catalog.entity_list",
    ("GET", "/catalog/entities/{entity_id:path}"): "catalog.entity_read",
    ("POST", "/catalog/lineage/neighbors"): "catalog.lineage",
    ("POST", "/catalog/lineage/impact"): "catalog.lineage",
    ("GET", "/catalog/export"): "catalog.export",
    ("GET", "/catalog/recertifications"): "catalog.recertifications",
    ("GET", "/map/domains/{domain_id}/viewport"): "map.viewport",
    ("GET", "/map/domains/{domain_id}/search"): "map.search",
    ("GET", "/map/domains/{domain_id}/neighborhood/{node_id:path}"): "map.neighborhood",
    ("POST", "/map/domains/{domain_id}/impact"): "map.impact",
    ("GET", "/replay/domains/{domain_id}/traces"): "replay.trace_list",
    ("GET", "/replay/domains/{domain_id}/traces/{trace_id}"): "replay.trace",
    ("GET", "/reports/domains/{domain_id}/reports"): "report.list",
    ("GET", "/reports/domains/{domain_id}/reports/{report_id}"): "report.read",
}


def _walk(dependant: Dependant) -> list[Any]:
    found: list[Any] = [dependant.call]
    for child in dependant.dependencies:
        found.extend(_walk(child))
    return found


def _audit_operations(dependant: Dependant) -> set[str]:
    """Operation names of every ``audited_read`` dependency under ``dependant``."""
    ops: set[str] = set()
    for call in _walk(dependant):
        if getattr(call, "__qualname__", "").startswith(_AUDITED_QUALNAME):
            # ``audited_read`` names the dependency ``audited_<operation with dots as _>``.
            ops.add(getattr(call, "__name__", ""))
    return ops


def _routes() -> dict[tuple[str, str], tuple[set[str], set[str]]]:
    """(method, normalised path) -> (read permissions held, audit dependency names)."""
    app = create_app(Settings(env="local"))
    table: dict[tuple[str, str], tuple[set[str], set[str]]] = {}
    for ctx in iter_route_contexts(app.routes):
        effective = getattr(ctx, "starlette_route", None)
        source: Any = (
            effective if effective is not None and hasattr(effective, "dependant") else ctx
        )
        dependant = getattr(source, "dependant", None) or getattr(
            ctx.original_route, "dependant", None
        )
        path = getattr(source, "path", None)
        if not isinstance(dependant, Dependant) or not isinstance(path, str):
            continue
        reads = set(_permissions(dependant)) & READ_PERMISSIONS
        if not reads:
            continue
        methods = sorted(getattr(source, "methods", None) or ["WS"])
        key_path = _VERSION_PREFIX.sub("", path)
        for method in methods:
            if method in {"HEAD", "OPTIONS"}:
                continue
            held, audits = table.setdefault((method, key_path), (set(), set()))
            held |= reads
            audits |= _audit_operations(dependant)
    return table


@pytest.fixture(scope="module")
def routes() -> dict[tuple[str, str], tuple[set[str], set[str]]]:
    return _routes()


def test_every_read_route_is_audited_or_consciously_exempt(
    routes: dict[tuple[str, str], tuple[set[str], set[str]]],
) -> None:
    undeclared = sorted(
        route
        for route, (_perms, audits) in routes.items()
        if not audits and route not in READ_AUDIT_EXEMPT
    )
    assert undeclared == [], (
        "read routes with neither audited_read nor a READ_AUDIT_EXEMPT entry (add one or the "
        f"other): {undeclared}"
    )


def test_exemptions_carry_a_reason_and_name_a_real_unaudited_route(
    routes: dict[tuple[str, str], tuple[set[str], set[str]]],
) -> None:
    groups = (FOLLOW_UP, NOT_TENANT_DATA, AUDITED_ELSEWHERE, MUTATION, "realtime")
    for route, reason in READ_AUDIT_EXEMPT.items():
        assert reason.startswith(tuple(f"{g}: " for g in groups)) and len(reason) > 30, route
        assert route in routes, f"stale exemption, no such read route: {route}"
        assert not routes[route][1], f"exempt but audited, drop the exemption: {route}"


def test_the_routes_this_prp_covered_stay_audited(
    routes: dict[tuple[str, str], tuple[set[str], set[str]]],
) -> None:
    for route, operation in PRP_83_AUDITED.items():
        assert route in routes, f"route is gone: {route}"
        expected = "audited_" + operation.replace(".", "_")
        assert expected in routes[route][1], (route, routes[route][1])
