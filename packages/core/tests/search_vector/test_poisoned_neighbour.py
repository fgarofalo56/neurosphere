"""A poisoned out-of-scope near-duplicate cannot change anything an in-scope caller sees."""

from __future__ import annotations

from .vec_helpers import World, agent, cid, domain_doc, make_scope, request

TERM = "reconcile quarterly ledger exceptions"


def _base() -> list[dict[str, object]]:
    items: list[dict[str, object]] = [domain_doc("alpha"), domain_doc("beta")]
    for i, text in enumerate(
        [
            "reconcile ledger entries monthly",
            "quarterly exceptions report generator",
            "invoice triage assistant",
            "ledger exceptions reconcile helper",
        ]
    ):
        items.append(agent("alpha", f"a{i}", text))
    return items


async def test_poison_does_not_change_in_scope_ranks_scores_or_counts() -> None:
    scope = make_scope([cid("domain", "alpha")])
    clean = await World(_base()).build()
    poisoned_entities = [
        *_base(),
        agent("beta", "poison", TERM),  # identical to the query: vector score 1.0, lexical top
        agent("beta", "poison2", TERM + " reconcile"),
    ]
    poisoned = await World(poisoned_entities).build()
    a = await clean.hybrid().search(scope, request(TERM))
    b = await poisoned.hybrid().search(scope, request(TERM))
    assert [h.model_dump() for h in a.hits] == [h.model_dump() for h in b.hits]
    assert (a.matched, a.partial, a.partial_reason) == (b.matched, b.partial, b.partial_reason)
    assert a.ranking == b.ranking == "hybrid"
    assert all("poison" not in h.id for h in b.hits)


async def test_poison_is_visible_to_the_caller_who_may_read_it() -> None:
    entities = [*_base(), agent("beta", "poison", TERM)]
    world = await World(entities).build()
    scope = make_scope([cid("domain", "beta")])
    result = await world.hybrid().search(scope, request(TERM))
    assert result.hits[0].id == cid("agent", "poison")
    assert result.hits[0].vector_score is not None
    assert result.hits[0].vector_score > 0.99
