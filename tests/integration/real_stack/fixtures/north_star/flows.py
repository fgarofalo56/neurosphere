"""Public-route flows of the north-star acceptance test: the maker-checker driver and readers."""

from __future__ import annotations

import json
import uuid
from typing import Any, Final
from urllib.parse import quote

from .harness import Caller, wait_for

DECIDED_STATES: Final = frozenset({"failed", "rolled_back", "expired"})
Doc = dict[str, Any]


def q(value: str) -> str:
    return quote(value, safe=":")


def idem(label: str) -> str:
    """An idempotency key (16 to 128 of ``[A-Za-z0-9._:-]``), unique per call."""
    return f"ns-north-star-{label}-{uuid.uuid4().hex[:12]}"


def intents_path(domain: str, intent_id: str | None = None) -> str:
    base = f"/api/v1/actions/domains/{q(domain)}/intents"
    return base if intent_id is None else f"{base}/{intent_id}"


async def read_intent(caller: Caller, domain: str, intent_id: str) -> Doc:
    got = await caller.get(intents_path(domain, intent_id))
    assert got.status_code == 200, (caller.name, got.status_code, got.text)
    body: Doc = got.json()
    return body


async def submit_for_approval(maker: Caller, domain: str, view: Doc) -> tuple[str, str]:
    """validate -> confirmation -> confirm as the maker; returns ``(intent_id, confirmation_hash)``.

    Every call is a public action route; the maker holds ``action.propose`` and ``action.execute``.
    """
    intent_id = str(view["intent"]["intent_id"])
    base = intents_path(domain, intent_id)
    validated = await maker.post(f"{base}/validate")
    assert validated.status_code == 200, (validated.status_code, validated.text)
    after = validated.json()["intent"]
    reason = (after["action_kind"], after["state"], after.get("status_reason"))
    assert after["state"] == "validated", (reason, json.dumps(after.get("prerequisite_results")))
    presented = await maker.post(f"{base}/confirmation")
    assert presented.status_code == 200, (presented.status_code, presented.text)
    bound = str(presented.json()["intent"]["confirmation_hash"])
    confirmed = await maker.post(f"{base}/confirm", {"confirmation_hash": bound})
    assert confirmed.status_code == 200, (confirmed.status_code, confirmed.text)
    state = confirmed.json()["intent"]["state"]
    assert state == "awaiting_approval", state
    return intent_id, bound


async def decide(checker: Caller, domain: str, intent_id: str, bound: str, reason: str) -> Any:
    return await checker.post(
        f"{intents_path(domain, intent_id)}/decisions",
        {"decision": "approved", "reason": reason, "confirmation_hash": bound},
    )


async def maker_checker(
    maker: Caller, checker: Caller, domain: str, view: Doc, *, what: str
) -> Doc:
    """Maker confirms; the maker's own approval is refused (403); the checker approves; wait for
    the ``actions`` worker to execute and verify. Returns the final intent view (state
    ``succeeded``)."""
    intent_id, bound = await submit_for_approval(maker, domain, view)
    own = await decide(maker, domain, intent_id, bound, "Synthetic self review")
    assert own.status_code == 403, (what, "self-approval", own.status_code, own.text)
    approved = await decide(checker, domain, intent_id, bound, "Synthetic checker review")
    assert approved.status_code == 200, (what, approved.status_code, approved.text)

    async def done() -> Doc | None:
        current = await read_intent(maker, domain, intent_id)
        state = current["intent"]["state"]
        assert state not in DECIDED_STATES, (what, state, current.get("execution"))
        return current if state == "succeeded" else None

    final: Doc = await wait_for(done, f"the executor to finish {what}", limit_s=120.0)
    return final


def evidence_refs(view: Doc) -> list[str]:
    return [str(e.get("ref") or e.get("evidence_id")) for e in view["intent"].get("evidence", [])]
