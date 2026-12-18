"""PRP-112 gotcha: grant publish, cap change and unpublish with a governance include present.

A grant re-plan renders the product policy from the grant alone; the governance include that
PRP-112 added is not drift and must survive. A cap change edits only the grant fragment. An
unpublish deletes the product policy (and so the include); the governance fragment stays until a
``remove`` runs (``test_apim_gov_enforcement`` covers that remove).
"""

from __future__ import annotations

from apim_gov_support import (  # pyright: ignore[reportMissingImports]
    BINDING_ID,
    GRANT_1,
    gov_plan,
    gov_request,
    grant_request,
    make_world,
    publish,
    publish_ops,
    reviewed,
    unpublish,
)
from neurosphere_connector_apim_gateway import (
    ApimGatewayConnector,
    InMemoryApim,
    gov_fragment_id,
)
from neurosphere_connector_apim_gateway.enforcement import gov_fragment_path
from neurosphere_connector_apim_gateway.grants import VERSION_PUBLISHED, publication_names
from neurosphere_connector_apim_gateway.policy_xml import gov_includes
from neurosphere_contracts.actions.v1.action_intent import PatchOperation

NAMES = publication_names(GRANT_1)
FRAGMENT_ID = gov_fragment_id(BINDING_ID)


def _policy(apim: InMemoryApim) -> str:
    return str(apim.resources[NAMES.product_policy][0]["value"])


async def _enforced() -> tuple[ApimGatewayConnector, InMemoryApim, str]:
    conn, apim, _ = make_world()
    record = await publish(conn, GRANT_1)
    await conn.apply(await reviewed(conn, gov_request(gov_plan([(GRANT_1, record)]))))
    assert gov_includes(_policy(apim)) == [FRAGMENT_ID]
    return conn, apim, record


async def test_grant_republish_keeps_the_governance_include_and_sees_no_drift() -> None:
    conn, apim, _ = await _enforced()
    req = grant_request(*publish_ops(), version=VERSION_PUBLISHED)
    plan = await conn.plan(req)
    policy_step = next(s for s in plan.steps if s.name == NAMES.product_policy)
    assert policy_step.changes is False
    apim.calls.clear()
    await conn.apply(await reviewed(conn, req))
    assert NAMES.product_policy not in {c.path for c in apim.writes()}
    assert gov_includes(_policy(apim)) == [FRAGMENT_ID]
    assert (await conn.verify(req)).matched is True


async def test_entra_republish_keeps_the_include_when_the_claim_block_changes() -> None:
    conn, apim, _ = await _enforced()
    req = grant_request(*publish_ops("entra"), version=VERSION_PUBLISHED)
    await conn.apply(await reviewed(conn, req))
    assert "validate-azure-ad-token" in _policy(apim)
    assert gov_includes(_policy(apim)) == [FRAGMENT_ID]


async def test_cap_change_edits_only_the_grant_fragment() -> None:
    conn, apim, _ = await _enforced()
    etag = apim.etag_of(NAMES.fragment)
    cap = grant_request(
        PatchOperation(op="test", path="/target/kind", value="model_api"),
        PatchOperation(op="test", path="/counter_key", value="subscription"),
        PatchOperation(op="replace", path="/limits/tokens_per_minute", value=8000),
        version=str(etag),
    )
    apim.calls.clear()
    await conn.apply(await reviewed(conn, cap))
    assert {c.path for c in apim.writes()} == {NAMES.fragment}
    governance = str(apim.resources[gov_fragment_path(BINDING_ID)][0]["value"])
    assert "llm-token-limit" not in governance  # the governance fragment carries no token limit
    assert gov_includes(_policy(apim)) == [FRAGMENT_ID]


async def test_unpublish_deletes_the_product_policy_and_leaves_the_fragment() -> None:
    conn, apim, record = await _enforced()
    governance = [r for r in apim.resources if r.startswith("policyFragments/ns-gov-")]
    assert governance == [gov_fragment_path(BINDING_ID)]
    await unpublish(conn, record)
    assert NAMES.product_policy not in apim.resources
    assert gov_fragment_path(BINDING_ID) in apim.resources
