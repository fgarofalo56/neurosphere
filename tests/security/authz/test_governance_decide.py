"""ABAC negative suite for ``GET /api/v1/governance/decide/status`` (PRP-114 item 5).

The suite world serves the real router table, so the decide routes are mounted;
``security.governance_policy.govpolicy_world`` seeds the extra principals. The status route reads
``govpolicy.read`` on the caller's own customer-control domain (there is no path domain, so the
wrong-domain and wrong-cloud dimensions are a principal that holds the permission elsewhere):

=========================  ===================================================================
Dimension                  Expected refusal
=========================  ===================================================================
no role                    403, denial recorded
permission missing         403 for the investigator (no ``govpolicy.read``)
wrong domain               403 ``target_out_of_scope`` for a finance steward (not the control
                           domain), naming the control domain
wrong customer             401 for another tenant's token
expired assignment         403 once the assignment lapsed (a finance steward: never in scope)
no token                   401
=========================  ===================================================================

The control-domain steward reads its own customer's producer counters only: another customer's
producer never appears.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import pytest
from neurosphere_api.governance.decide.router import configure_decide
from neurosphere_core.auth.scope import Role
from neurosphere_core.auth.scope.permissions import customer_control_domain_id

from ..governance_policy.govpolicy_world import Extra, GovDep, GovWorld, install
from .world import Who, build_world, run

_HARNESS = Path(__file__).resolve().parents[3] / "services/api/tests/governance_decide_api"
if str(_HARNESS) not in sys.path:
    sys.path.insert(0, str(_HARNESS))

from decide_api_harness import build_world as build_decide_world  # noqa: E402  # pyright: ignore[reportMissingImports]

PATH: Final = "/api/v1/governance/decide/status"
FIN: Final = "finance"
STAMP: Final = datetime(2027, 1, 15, 9, 0, tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _seed() -> GovWorld:
    gw = install(build_world())
    decide = run(build_decide_world())
    decide.counters.seen("prod-contoso", "commercial", "contoso", STAMP)
    decide.counters.seen("prod-fabrikam", "commercial", "fabrikam", STAMP)
    for customer in ("contoso", "fabrikam"):
        configure_decide(gw[customer].dep.app, decide.service)
    return gw


@pytest.fixture(scope="module")
def seeded() -> GovWorld:
    return _seed()


def _refused(
    gd: GovDep, headers: dict[str, str], *, status: int = 403, recorded: bool = True
) -> Any:
    attempts = len(gd.dep.recorder.attempts)
    response = gd.dep.client.get(PATH, headers=headers)
    assert response.status_code == status, response.text
    if recorded:
        assert len(gd.dep.recorder.attempts) == attempts + 1, "no denial was recorded"
    assert "prod-" not in response.text
    return response


def test_no_role_is_denied(seeded: GovWorld) -> None:
    gd = seeded["contoso"]
    _refused(gd, gd.bearer_extra(Extra.NO_ROLE))


def test_role_without_govpolicy_read_is_denied(seeded: GovWorld) -> None:
    gd = seeded["contoso"]
    _refused(gd, gd.bearer_extra(Extra.INVESTIGATOR))


def test_steward_of_another_domain_is_denied(seeded: GovWorld) -> None:
    gd = seeded["contoso"]
    response = _refused(gd, gd.dep.bearer(Who("contoso", FIN, Role.DOMAIN_STEWARD)))
    assert response.json()["reason"] == "target_out_of_scope"
    control = customer_control_domain_id("commercial", "contoso")
    assert gd.dep.recorder.attempts[-1].domain_id == control


def test_expired_assignment_is_denied(seeded: GovWorld) -> None:
    gd = seeded["contoso"]
    _refused(gd, gd.bearer_extra(Extra.EXPIRED))


def test_another_customers_token_is_not_accepted(seeded: GovWorld) -> None:
    gd = seeded["contoso"]
    foreign = gd.bearer_extra(Extra.CONTROL, customer="fabrikam")
    _refused(gd, foreign, status=401, recorded=False)


def test_no_token_is_401(seeded: GovWorld) -> None:
    _refused(seeded["contoso"], {}, status=401, recorded=False)


def test_control_steward_sees_only_its_own_customer(seeded: GovWorld) -> None:
    for customer, other in (("contoso", "fabrikam"), ("fabrikam", "contoso")):
        gd = seeded[customer]
        response = gd.dep.client.get(PATH, headers=gd.bearer_extra(Extra.CONTROL))
        assert response.status_code == 200, response.text
        document = response.json()
        assert [p["producer_id"] for p in document["producers"]] == [f"prod-{customer}"]
        assert document["advisory"] is True
        assert f"prod-{other}" not in response.text and other not in response.text
