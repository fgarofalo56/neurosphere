"""ABAC negative suite for the estate coverage route (PRP-117 item 4).

The suite world serves the real router table, so ``GET /api/v1/admin/sources/coverage`` is
mounted; this module installs the coverage plane on each deployment.

==================================  ==========================================================
Dimension                           Expected result
==================================  ==========================================================
member of a domain, no role         403 ``permission_missing``, denial recorded
viewer / analyst / auditor          403 (holds no ``config.manage``), denial recorded
ordinary domain admin               403 ``customer_scope_required``, denial recorded
expired control-domain admin        403, denial recorded
other customer's token              401 (never accepted by this deployment)
other customer's admin              sees only its own statuses (customer from the scope)
customer-level config.manage        200: every installed connector merged with the statuses
no token                            401
==================================  ==========================================================

A leak test greps the answer: no resume watermark, lease data, URL, GUID or secret-shaped value.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any

import pytest
from neurosphere_api.admin.sources.coverage import CoveragePlane, configure_coverage
from neurosphere_api.admin.sources.coverage.service import CoverageConfig
from neurosphere_core.admin.estate import (
    ConnectorStatus,
    InMemoryConnectorLeaseStore,
    InMemoryConnectorStatusRepository,
)
from neurosphere_core.auth.scope import Role

from .test_admin_connectors import (  # pyright: ignore[reportPrivateUsage]
    ADMIN,
    CONTROL_ADMIN_OID,
    DENIED_ROLES,
    EXPIRED_CONTROL_OID,
    _bearer,
    _seed,
)
from .world import Deployment, Who, World, run

PATH = "/api/v1/admin/sources/coverage"
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)


def _status(customer: str, config_id: str, **over: Any) -> ConnectorStatus:
    body: dict[str, Any] = {
        "customer_id": customer,
        "cloud": "commercial",
        "config_id": config_id,
        "connector_kind": "m365_copilot",
        "display_name": "M365 Copilot",
        "state": "healthy",
        "verification_file": "docs/connectors/verification/m365-copilot.md",
        "updated_at": NOW,
        "last_run_at": NOW,
        "last_success_at": NOW,
        "resume_watermark": NOW,
    }
    body.update(over)
    return ConnectorStatus(**body)


def _lister(customer: str) -> Any:
    """The customer's active configs (one m365 config each, named after the customer)."""

    async def configs(customer_id: str) -> list[CoverageConfig]:
        assert customer_id == customer, "the lister is asked for the caller's customer only"
        return [CoverageConfig(f"{customer}-cfg", "m365_copilot", True, None)]

    return configs


@pytest.fixture
def cworld(world: World) -> tuple[World, dict[str, InMemoryConnectorStatusRepository]]:
    repos: dict[str, InMemoryConnectorStatusRepository] = {}
    for name, dep in world.deployments.items():
        repos[name] = InMemoryConnectorStatusRepository(InMemoryConnectorLeaseStore())
        configure_coverage(
            dep.app,
            CoveragePlane(statuses=repos[name], configs=_lister(dep.customer), clock=lambda: NOW),
        )
        _seed(dep, CONTROL_ADMIN_OID, expires_in=7 * 24 * 3600)
        _seed(dep, EXPIRED_CONTROL_OID, expires_in=10)
    return world, repos


def _audit_count(dep: Deployment) -> int:
    return sum(1 for (_c, d) in dep.audit_store._docs if d != "tail")  # pyright: ignore[reportPrivateUsage]


def _assert_denied(dep: Deployment, headers: dict[str, str], *, reason: str | None = None) -> None:
    attempts, audited = len(dep.recorder.attempts), _audit_count(dep)
    response = dep.client.get(PATH, headers=headers)
    assert response.status_code == 403, f"{response.status_code} {response.text}"
    if reason is not None:
        assert response.json()["reason"] == reason, response.text
    assert len(dep.recorder.attempts) == attempts + 1, "no denial was recorded"
    assert _audit_count(dep) == audited + 1, "the denial record was not persisted"


def test_a_member_with_no_role_is_denied_and_recorded(
    cworld: tuple[World, dict[str, InMemoryConnectorStatusRepository]],
) -> None:
    from .test_sources_status import NO_ROLE_OID, _seed_member  # pyright: ignore[reportPrivateUsage]

    dep = cworld[0]["contoso"]
    _seed_member(dep, NO_ROLE_OID, ())
    _assert_denied(dep, _bearer(dep, NO_ROLE_OID), reason="permission_missing")


@pytest.mark.parametrize("role", DENIED_ROLES, ids=lambda r: r.value)
def test_roles_without_config_manage_are_denied_and_recorded(
    cworld: tuple[World, dict[str, InMemoryConnectorStatusRepository]], role: Role
) -> None:
    dep = cworld[0]["contoso"]
    _assert_denied(dep, dep.bearer(Who("contoso", "finance", role)))


def test_a_domain_only_admin_is_denied_and_recorded(
    cworld: tuple[World, dict[str, InMemoryConnectorStatusRepository]],
) -> None:
    dep = cworld[0]["contoso"]
    _assert_denied(dep, dep.bearer(ADMIN), reason="customer_scope_required")


def test_an_expired_control_admin_is_denied_and_recorded(
    cworld: tuple[World, dict[str, InMemoryConnectorStatusRepository]],
) -> None:
    world, _ = cworld
    dep = world["contoso"]
    world.clock.advance(11)
    _assert_denied(dep, _bearer(dep, EXPIRED_CONTROL_OID))


def test_the_wrong_customers_token_and_no_token_are_401(
    cworld: tuple[World, dict[str, InMemoryConnectorStatusRepository]],
) -> None:
    world, _ = cworld
    contoso, fabrikam = world["contoso"], world["fabrikam"]
    assert fabrikam.client.get(PATH, headers=_bearer(contoso, CONTROL_ADMIN_OID)).status_code == 401
    assert contoso.client.get(PATH).status_code == 401


def test_the_customer_comes_from_the_scope_not_the_request(
    cworld: tuple[World, dict[str, InMemoryConnectorStatusRepository]],
) -> None:
    world, repos = cworld
    run(repos["contoso"].save_static(_status("contoso", "contoso-cfg")))
    run(repos["fabrikam"].save_static(_status("fabrikam", "fabrikam-cfg")))
    fab = world["fabrikam"]
    response = fab.client.get(
        PATH, headers=_bearer(fab, CONTROL_ADMIN_OID), params={"customer_id": "contoso"}
    )
    assert response.status_code == 200, response.text
    ids = {i["config_id"] for i in response.json()["items"]}
    assert "fabrikam-cfg" in ids and "contoso-cfg" not in ids


def test_a_customer_level_admin_reads_every_installed_connector_merged(
    cworld: tuple[World, dict[str, InMemoryConnectorStatusRepository]],
) -> None:
    world, repos = cworld
    run(repos["contoso"].save_static(_status("contoso", "contoso-cfg")))
    dep = world["contoso"]
    response = dep.client.get(PATH, headers=_bearer(dep, CONTROL_ADMIN_OID))
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    kinds = [i["connector_kind"] for i in items]
    assert kinds == sorted(kinds) and "cursor" in kinds
    assert [i["state"] for i in items if i["connector_kind"] == "m365_copilot"] == ["healthy"]
    assert next(i for i in items if i["connector_kind"] == "cursor")["state"] == "not_built"


def test_the_answer_leaks_nothing_it_should_not(
    cworld: tuple[World, dict[str, InMemoryConnectorStatusRepository]],
) -> None:
    world, repos = cworld
    run(repos["contoso"].save_static(_status("contoso", "contoso-cfg")))
    dep = world["contoso"]
    text = dep.client.get(PATH, headers=_bearer(dep, CONTROL_ADMIN_OID)).text
    json.loads(text)
    assert "watermark" not in text and "lease" not in text and "holder" not in text
    assert "http" not in text and "://" not in text
    assert not re.search(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-", text)
    assert not re.search(r"(?i)secret|password|token|credential", text)


def test_an_unconfigured_plane_is_503_after_authorization(
    cworld: tuple[World, dict[str, InMemoryConnectorStatusRepository]],
) -> None:
    world, _ = cworld
    dep = world["contoso"]
    configure_coverage(dep.app, None)
    assert dep.client.get(PATH, headers=_bearer(dep, CONTROL_ADMIN_OID)).status_code == 503
    _assert_denied(dep, dep.bearer(ADMIN))
