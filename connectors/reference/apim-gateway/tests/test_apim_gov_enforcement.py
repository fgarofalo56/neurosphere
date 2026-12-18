"""PRP-112 item 3: ``gateway_policy_apply`` through the APIM connector (in-memory twin only).

Criteria covered here (connector side): 3 (only ``ns-gov-*`` fragments and owned ``ns-grant-*``
product policies are written; anything else ``resource_not_owned``), 5 (dependency order, verify
reads back, rollback to captured prior), 7 (``remove`` deletes only created fragments, restores
prior product policies, an unpublished product counts as removed) and 8 (Government and observe
mode never write).
"""

from __future__ import annotations

import pytest
from apim_gov_support import (  # pyright: ignore[reportMissingImports]
    BINDING_ID,
    BINDING_TARGET,
    GRANT_1,
    GRANT_2,
    KIND,
    VERSION_GOV_ABSENT,
    VERSION_GOV_PRESENT,
    gov_plan,
    gov_request,
    grant_request,
    make_world,
    publish,
    publish_ops,
    reviewed,
    unpublish,
)
from apim_write_support import (  # pyright: ignore[reportMissingImports]
    GATEWAY,
    GOV_GATEWAY,
    SERVICE_ETAG,
    mode_handler,
)
from neurosphere_connector_apim_gateway import (
    ApimGatewayAdvisoryConnector,
    ApimGatewayConnector,
    InMemoryApim,
    InMemoryApplyRecordStore,
    create_apim_connector,
    default_translators,
    gov_fragment_id,
)
from neurosphere_connector_apim_gateway.compare import normalize_xml
from neurosphere_connector_apim_gateway.enforcement import gov_fragment_path
from neurosphere_connector_apim_gateway.grants import VERSION_UNPUBLISHED, publication_names
from neurosphere_connector_apim_gateway.policy_xml import gov_includes
from neurosphere_core.errors import (
    CapabilityUnavailableError,
    InvalidSchemaError,
    StaleVersionError,
)

FRAGMENT = gov_fragment_path(BINDING_ID)
FRAGMENT_ID = gov_fragment_id(BINDING_ID)
P1 = publication_names(GRANT_1).product_policy
P2 = publication_names(GRANT_2).product_policy


def _policy(apim: InMemoryApim, name: str) -> str:
    return str(apim.resources[name][0]["value"])


def test_fragment_id_is_namespaced_and_stable() -> None:
    assert FRAGMENT_ID.startswith("ns-gov-")
    assert len(FRAGMENT_ID) == len("ns-gov-") + 12
    assert gov_fragment_id(BINDING_ID) == FRAGMENT_ID
    assert FRAGMENT == f"policyFragments/{FRAGMENT_ID}"


async def test_canary_apply_writes_fragment_then_product_policy_and_verifies() -> None:
    conn, apim, records = make_world()
    r1 = await publish(conn, GRANT_1)
    await publish(conn, GRANT_2)
    before_p2 = _policy(apim, P2)
    apim.calls.clear()

    req = await reviewed(conn, gov_request(gov_plan([(GRANT_1, r1)])))
    assert req.proposed_diff.operations[0].path == "/plan_digest"
    assert req.proposed_diff.operations[0].op == "test"
    assert apim.writes() == []  # dry run reads only

    result = await conn.apply(req)
    puts = [c.path for c in apim.writes() if c.method == "PUT"]
    assert puts == [FRAGMENT, P1]  # dependency order: fragment before the policy including it
    assert gov_includes(_policy(apim, P1)) == [FRAGMENT_ID]
    assert _policy(apim, P2) == before_p2  # the canary touched one product only
    assert result.version_after == VERSION_GOV_PRESENT

    verified = await conn.verify(req)
    assert verified.matched is True
    record = await records.latest(str(result.rollback_token))
    assert record is not None and record.status == "succeeded"
    assert record.target == BINDING_TARGET
    owned = {s.name: s.ownership.value for s in record.steps}
    assert owned == {FRAGMENT: "created", P1: "found"}


async def test_widening_to_all_adds_the_include_to_every_owned_product() -> None:
    conn, apim, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    r2 = await publish(conn, GRANT_2)
    canary = await conn.apply(await reviewed(conn, gov_request(gov_plan([(GRANT_1, r1)]))))
    plan = gov_plan(
        [(GRANT_1, r1), (GRANT_2, r2)], rollout="all", records=(str(canary.rollback_token),)
    )
    apim.calls.clear()
    widened = await conn.apply(await reviewed(conn, gov_request(plan, version=VERSION_GOV_PRESENT)))
    puts = [c.path for c in apim.writes() if c.method == "PUT"]
    assert puts == [P2]  # fragment and canary product unchanged: nothing rewritten
    assert gov_includes(_policy(apim, P1)) == [FRAGMENT_ID]
    assert gov_includes(_policy(apim, P2)) == [FRAGMENT_ID]
    assert widened.rollback_token != canary.rollback_token


@pytest.mark.parametrize("case", ["unknown_record", "other_grant_record", "unpublished_record"])
async def test_products_not_owned_are_refused_and_nothing_is_written(case: str) -> None:
    conn, apim, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    r2 = await publish(conn, GRANT_2)
    record = {"unknown_record": "apply-999", "other_grant_record": r2}.get(case, r1)
    if case == "unpublished_record":
        await unpublish(conn, r1)
    apim.calls.clear()
    with pytest.raises(InvalidSchemaError) as exc:
        await conn.dry_run(gov_request(gov_plan([(GRANT_1, record)])))
    assert exc.value.reason == "resource_not_owned"
    assert apim.writes() == []


async def test_a_customer_product_can_never_be_addressed() -> None:
    """Product names come from the grant id: a customer product name is not expressible."""
    conn, apim, _ = make_world()
    apim.seed("products/customer-prod", {"displayName": "Customer"})
    apim.seed("products/customer-prod/policies/policy", {"format": "rawxml", "value": "<x/>"})
    r1 = await publish(conn, GRANT_1)
    apim.calls.clear()
    plan = gov_plan([(GRANT_1, r1)])
    req = await reviewed(conn, gov_request(plan))
    await conn.apply(req)
    touched = {c.path for c in apim.writes()}
    assert touched == {FRAGMENT, P1}
    assert all(p.startswith(("policyFragments/ns-gov-", "products/ns-grant-")) for p in touched)


async def test_without_a_record_store_ownership_is_unverifiable() -> None:
    conn, apim, _ = make_world(with_records=False)
    apim.seed(P1, {"format": "rawxml", "value": "<policies><inbound><base /></inbound></policies>"})
    with pytest.raises(CapabilityUnavailableError) as exc:
        await conn.dry_run(gov_request(gov_plan([(GRANT_1, "apply-1")])))
    assert exc.value.reason == "ownership_unverifiable"
    assert apim.writes() == []


async def test_a_plan_for_another_gateway_or_binding_is_refused() -> None:
    conn, _, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    other = gov_plan([(GRANT_1, r1)], gateway_id="gw-" + "b" * 32)
    with pytest.raises(InvalidSchemaError) as exc:
        await conn.dry_run(gov_request(other))
    assert exc.value.reason == "wrong_entity"
    req = gov_request(gov_plan([(GRANT_1, r1)]))
    moved = req.model_copy(
        update={"target": req.target.model_copy(update={"canonical_id": BINDING_TARGET + "x"})}
    )
    with pytest.raises(InvalidSchemaError) as exc:
        await conn.dry_run(moved)
    assert exc.value.reason == "wrong_entity"


async def test_apply_without_the_reviewed_digest_or_with_a_moved_gateway_is_refused() -> None:
    conn, apim, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    with pytest.raises(InvalidSchemaError) as exc:
        await conn.apply(gov_request(gov_plan([(GRANT_1, r1)])))
    assert exc.value.reason == "plan_digest_required"
    req = await reviewed(conn, gov_request(gov_plan([(GRANT_1, r1)])))
    # Someone edits the grant product policy after review: the re-planned digest moves.
    props, etag = apim.resources[P1]
    apim.resources[P1] = (
        {
            **props,
            "value": "<policies><inbound><base /></inbound><backend><base /></backend>"
            "<outbound><base /></outbound><on-error><base /></on-error></policies>",
        },
        etag,
    )
    with pytest.raises(StaleVersionError) as stale:
        await conn.apply(req)
    assert stale.value.reason == "plan_digest_mismatch"


async def test_kind_and_grammar_are_tied() -> None:
    conn, _, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    req = gov_request(gov_plan([(GRANT_1, r1)]))
    conn.check_action(KIND, req)
    with pytest.raises(InvalidSchemaError) as exc:
        conn.check_action("grant_publish", req)
    assert exc.value.reason == "action_kind_mismatch"
    with pytest.raises(InvalidSchemaError):
        conn.check_action(KIND, grant_request(*publish_ops(), version=VERSION_UNPUBLISHED))


async def test_forced_verify_mismatch_rolls_back_to_the_captured_prior() -> None:
    conn, apim, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    before = _policy(apim, P1)
    req = await reviewed(conn, gov_request(gov_plan([(GRANT_1, r1)])))
    applied = await conn.apply(req)
    # The gateway now holds something else under the same ETag (a forced mismatch).
    props, etag = apim.resources[FRAGMENT]
    apim.resources[FRAGMENT] = ({**props, "value": "<fragment />"}, etag)
    verified = await conn.verify(req)
    assert verified.matched is False
    rolled = await conn.rollback(applied)
    assert rolled.status == "rolled_back"
    assert FRAGMENT not in apim.resources
    assert normalize_xml(_policy(apim, P1)) == normalize_xml(before)


async def test_remove_restores_prior_policies_and_deletes_only_the_created_fragment() -> None:
    conn, apim, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    r2 = await publish(conn, GRANT_2)
    before = {P1: _policy(apim, P1), P2: _policy(apim, P2)}
    canary = await conn.apply(await reviewed(conn, gov_request(gov_plan([(GRANT_1, r1)]))))
    widen = gov_plan(
        [(GRANT_1, r1), (GRANT_2, r2)], rollout="all", records=(str(canary.rollback_token),)
    )
    widened = await conn.apply(
        await reviewed(conn, gov_request(widen, version=VERSION_GOV_PRESENT))
    )

    remove = gov_plan(
        [], stage="remove", records=(str(canary.rollback_token), str(widened.rollback_token))
    )
    req = await reviewed(conn, gov_request(remove, version=VERSION_GOV_PRESENT))
    apim.calls.clear()
    await conn.apply(req)
    assert FRAGMENT not in apim.resources
    for name, xml in before.items():
        assert normalize_xml(_policy(apim, name)) == normalize_xml(xml)
    ops = [(c.method, c.path) for c in apim.writes()]
    assert ops[-1] == ("DELETE", FRAGMENT)  # the include goes before the fragment it names
    assert (await conn.verify(req)).matched is True


async def test_remove_keeps_a_found_fragment() -> None:
    """A fragment the applies only found (never created) is not deleted."""
    conn, apim, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    from neurosphere_connector_apim_gateway.enforcement import render_gov_fragment
    from neurosphere_connector_apim_gateway.policies import fragment_payload

    plan = gov_plan([(GRANT_1, r1)])
    apim.seed(FRAGMENT, fragment_payload(render_gov_fragment(plan)))
    applied = await conn.apply(await reviewed(conn, gov_request(plan, version=VERSION_GOV_PRESENT)))
    remove = gov_plan([], stage="remove", records=(str(applied.rollback_token),))
    await conn.apply(await reviewed(conn, gov_request(remove, version=VERSION_GOV_PRESENT)))
    assert FRAGMENT in apim.resources
    assert gov_includes(_policy(apim, P1)) == []


async def test_remove_after_grant_unpublish_counts_the_product_as_removed() -> None:
    conn, apim, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    applied = await conn.apply(await reviewed(conn, gov_request(gov_plan([(GRANT_1, r1)]))))
    await unpublish(conn, r1)
    assert P1 not in apim.resources
    remove = gov_plan([], stage="remove", records=(str(applied.rollback_token),))
    req = await reviewed(conn, gov_request(remove, version=VERSION_GOV_PRESENT))
    await conn.apply(req)
    assert FRAGMENT not in apim.resources
    assert (await conn.verify(req)).matched is True


async def test_remove_refuses_records_of_another_binding() -> None:
    conn, _, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    remove = gov_plan([], stage="remove", records=(r1,))  # a grant publish record
    with pytest.raises(InvalidSchemaError) as exc:
        await conn.dry_run(gov_request(remove, version=VERSION_GOV_PRESENT))
    assert exc.value.reason == "ownership_record_mismatch"


async def test_observe_mode_never_plans() -> None:
    apim = InMemoryApim(service_etag=SERVICE_ETAG)
    records = InMemoryApplyRecordStore()
    conn = ApimGatewayConnector(
        GATEWAY,
        apim,
        records=records,
        mode=mode_handler(apim, mode="observe"),
        translators=default_translators(records=records, paths=None),
    )
    with pytest.raises(CapabilityUnavailableError) as exc:
        await conn.dry_run(gov_request(gov_plan([(GRANT_1, "apply-1")])))
    assert exc.value.reason == "gateway_observe_mode"
    assert apim.writes() == []


def test_government_gateway_is_advisory() -> None:
    apim = InMemoryApim()
    records = InMemoryApplyRecordStore()
    connector = create_apim_connector(
        GOV_GATEWAY,
        apim,
        records=records,
        mode=mode_handler(apim, GOV_GATEWAY),
        translators=default_translators(records=records, paths=None),
    )
    assert isinstance(connector, ApimGatewayAdvisoryConnector)
    assert connector.advisory is True
    assert connector.manifest.write_support.actions == []


def test_target_version_is_presence_of_the_fragment() -> None:
    assert (VERSION_GOV_ABSENT, VERSION_GOV_PRESENT) == (
        "gov-fragment-absent",
        "gov-fragment-present",
    )


async def test_stale_target_version_is_refused() -> None:
    conn, _, _ = make_world()
    r1 = await publish(conn, GRANT_1)
    with pytest.raises(StaleVersionError):
        await conn.dry_run(gov_request(gov_plan([(GRANT_1, r1)]), version=VERSION_GOV_PRESENT))
