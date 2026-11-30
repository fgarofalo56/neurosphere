"""Approval routes declare permissions and public bodies expose no trusted checks."""

from neurosphere_api.app import create_app
from neurosphere_api.authz import route_inventory
from neurosphere_core.cloud import Settings


def test_approval_routes_declare_domain_permissions():
    app = create_app(Settings(env="local"))
    entries = [e for e in route_inventory(app) if e.path.startswith("/api/v1/catalog/approvals/")]
    assert len(entries) == 4
    for entry in entries:
        assert entry.compliant and not entry.public
        assert entry.permissions == (
            ("action.propose",) if "POST" in entry.methods else ("data.read",)
        )
    assert (
        "prerequisite_results"
        not in app.openapi()["components"]["schemas"]["DraftIntentBody"]["properties"]
    )
