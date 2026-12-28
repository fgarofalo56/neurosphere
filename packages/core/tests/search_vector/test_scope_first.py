"""Scope first: both legs trim by scope before ranking; parity with the fixture scope rule."""

from __future__ import annotations

from neurosphere_core.search.fixture import FixtureSearchIndex
from neurosphere_core.search.vector import VectorQuery, scope_matcher

from .vec_helpers import World, agent, cid, domain_doc, make_scope, request

ALPHA, BETA = cid("domain", "alpha"), cid("domain", "beta")


def _entities() -> list[dict[str, object]]:
    items: list[dict[str, object]] = [domain_doc("alpha"), domain_doc("beta")]
    for i in range(6):
        items.append(agent("alpha", f"a{i}", f"invoice dispute resolver {i}"))
        items.append(agent("beta", f"b{i}", f"invoice dispute resolver {i}"))
    return items


async def test_each_scope_sees_only_its_domain_in_hybrid() -> None:
    world = await World(_entities()).build()
    search = world.hybrid()
    for domain, other in (("alpha", "b"), ("beta", "a")):
        scope = make_scope([cid("domain", domain)])
        result = await search.search(scope, request("invoice dispute resolver", limit=20))
        assert result.ranking == "hybrid"
        assert result.hits
        assert all(f":agent:{other}" not in h.id for h in result.hits)
        own = "a" if domain == "alpha" else "b"
        assert all(f":agent:{own}" in h.id or f":domain:{domain}" in h.id for h in result.hits)


async def test_vector_leg_never_scores_out_of_scope_vectors() -> None:
    world = await World(_entities()).build()
    scope = make_scope([ALPHA])
    values = world.index.vector_of(cid("agent", "b0"))
    assert values is not None
    leg = await world.index.query(
        scope,
        request("invoice dispute resolver"),
        VectorQuery(values=values, space=world.index.space),
        limit=50,
    )
    assert leg.hits
    assert all(":agent:a" in i or ":domain:alpha" in i for i, _ in leg.hits)
    assert leg.matched == len(leg.hits)  # the count covers authorized documents only


async def test_scope_matcher_matches_the_fixture_index() -> None:
    world = await World(_entities()).build()
    fixture = FixtureSearchIndex(world.documents)
    for domains in ([ALPHA], [BETA], [ALPHA, BETA], []):
        scope = make_scope(domains)
        req = request("invoice")
        matches = scope_matcher(scope, req)
        mine = {d.id for d in world.documents if matches(d)}
        theirs = {d.id for d in fixture._in_scope(scope, req)}
        assert mine == theirs


async def test_filters_only_narrow() -> None:
    world = await World(_entities()).build()
    scope = make_scope([ALPHA])
    req = request("invoice dispute resolver")
    narrowed = req.model_copy(
        update={"filters": req.filters.model_copy(update={"domain_ids": [BETA]})}
    )
    result = await world.hybrid().search(scope, narrowed)
    assert result.hits == []


async def test_other_customer_and_cloud_are_invisible() -> None:
    world = await World(_entities()).build()
    scope = make_scope([ALPHA], customer="other")
    result = await world.hybrid().search(scope, request("invoice dispute resolver"))
    assert result.hits == []
