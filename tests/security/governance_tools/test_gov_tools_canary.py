"""PRP-116 security suite: captured content can never leave through a governance tool.

* Canary: interaction records whose content pointer, digest and principal carry a canary string
  go through ``search_interactions``; no returned row (or its repr) contains the canary.
* No tool's argument schema or row model has a content-shaped field (``text``, ``content``,
  ``prompt``, ``response``, ``messages``, ``body``, ``content_ref``), and an extra
  ``content_ref`` argument is refused (``extra='forbid'``).
* ABAC: an expired role, another customer and a principal without roles read nothing.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from neurosphere_contracts.interactions.v1.interaction_record import InteractionRecord
from neurosphere_contracts.scope.v1.identity_scope import IdentityScope as ContractScope
from neurosphere_core.copilot.tools import (
    GOVERNANCE_TOOL_NAMES,
    ToolPermissionError,
    ToolRegistry,
    governance_specs,
)
from neurosphere_core.copilot.tools.governance_models import (
    ExceptionRequestRow,
    InteractionRow,
    ModeChangeDraftRow,
    PolicyRow,
    TrailRow,
    ViolationExplanationRow,
    ViolationRow,
    content_shaped_fields,
)
from neurosphere_core.copilot.tools.governance_ports import (
    GovernanceToolContext,
    GovernanceToolPorts,
    InteractionMetadataQuery,
)
from neurosphere_core.errors import ForbiddenError
from neurosphere_core.scope import IdentityScope

CANARY = "ns-canary-7f3a9c"
CUSTOMER = "acme"
DOMAIN = "commercial:acme:neurosphere:domain:support"
NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)


def _scope(
    tag: str, roles: list[tuple[str, str | None]], customer: str = CUSTOMER
) -> IdentityScope:
    domain = DOMAIN.replace(":acme:", f":{customer}:")
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "cloud": "commercial",
        "customer_id": customer,
        "principal": {
            "principal_id": f"commercial:{customer}:entra:person:p-{tag * 64}",
            "principal_pseudonym": f"p-{tag * 64}",
            "principal_kind": "user",
        },
        "roles": [
            {"role": role, "domain_ids": [domain], **({"expires_at": exp} if exp else {})}
            for role, exp in roles
        ],
        "allowed_domains": [domain] if roles else [],
        "allowed_resources": [],
        "policy_version": "v1",
        "derived_at": "2026-01-01T00:00:00Z",
        "scope_hash": "sha256:" + hashlib.sha256(tag.encode()).hexdigest(),
    }
    return IdentityScope._from_verified_contract(  # pyright: ignore[reportPrivateUsage]
        ContractScope.model_validate(payload)
    )


ANALYST = _scope("a", [("analyst", None)])
EXPIRED = _scope("b", [("security_auditor", "2026-06-01T00:00:00Z")])
OTHER_CUSTOMER = _scope("c", [("analyst", None)], customer="globex")
NO_ROLE = _scope("d", [])


def _record() -> InteractionRecord:
    return InteractionRecord.model_validate(
        {
            "schema_version": "1.2.0",
            "interaction_id": str(uuid.uuid4()),
            "cloud": "commercial",
            "customer_id": CUSTOMER,
            "domain_id": DOMAIN,
            "source_id": "otel-gateway",
            "event_id": "evt-1",
            "correlation_id": "corr-1",
            "capture_source": "edge_push",
            "occurred_at": "2026-12-01T10:15:00Z",
            "captured_at": "2026-12-01T10:15:01Z",
            "agent_id": "commercial:acme:neurosphere:agent:support-bot",
            "tool_id": None,
            "principal_id": f"commercial:acme:entra:person:p-{'9' * 64}",
            "capture_policy_id": "support-capture",
            "capture_policy_version": 2,
            "detector_set_version": "detectors-1.0",
            "redaction_state": "redacted",
            "parts": [{"part": "prompt", "char_count": 40, "truncated": False}],
            "content_ref": {
                "pointer": f"content/{CANARY}",
                "kek_uri": f"https://acme-kv.vault.azure.net/keys/{CANARY}",
                "algorithm": "aes_256_gcm",
                "byte_length": 120,
                "ciphertext_sha256": hashlib.sha256(CANARY.encode()).hexdigest(),
            },
            "findings_summary": [{"category": "us_ssn", "count": 2, "action": "replaced"}],
            "sensitivity_categories": ["pii"],
            "data_asset_ids": [],
            "expires_at": "2027-02-18T10:15:01Z",
        }
    )


class _Interactions:
    async def search(
        self, scope: IdentityScope, domain_id: str, query: InteractionMetadataQuery
    ) -> list[InteractionRecord]:
        return [_record(), _record()]


def _registry() -> ToolRegistry:
    context = GovernanceToolContext(
        ports=GovernanceToolPorts(interactions=_Interactions()),
        channel="chat",
        correlation_id="corr-canary",
        drafter=None,
        clock=lambda: NOW,
    )
    return ToolRegistry(governance_specs(context))


async def test_canary_never_leaves_through_search_interactions() -> None:
    result = await _registry().invoke("search_interactions", {}, ANALYST)
    assert len(result.records) == 2
    digest = hashlib.sha256(CANARY.encode()).hexdigest()
    for text in (repr(result), *(repr(r.data) for r in result.records)):
        assert CANARY not in text
        assert digest not in text
        assert "content_ref" not in text and "principal_id" not in text


def test_no_governance_schema_has_a_content_shaped_field() -> None:
    rows = (
        PolicyRow,
        ViolationRow,
        ViolationExplanationRow,
        InteractionRow,
        TrailRow,
        ExceptionRequestRow,
        ModeChangeDraftRow,
    )
    for row in rows:
        assert content_shaped_fields(row.model_json_schema()) == [], row.__name__
    for spec in _registry().manifest():
        assert content_shaped_fields(spec.args_model.model_json_schema()) == [], spec.name
    assert len(GOVERNANCE_TOOL_NAMES) == 7


@pytest.mark.parametrize("field", ["content_ref", "text", "prompt", "messages"])
async def test_a_content_argument_is_refused(field: str) -> None:
    with pytest.raises(ForbiddenError):
        await _registry().invoke("search_interactions", {field: "x"}, ANALYST)


@pytest.mark.parametrize("scope", [EXPIRED, NO_ROLE], ids=["expired", "none"])
async def test_abac_denies_reads_without_a_live_grant(scope: IdentityScope) -> None:
    with pytest.raises(ToolPermissionError):
        await _registry().invoke("search_interactions", {}, scope)


async def test_rows_of_another_customer_are_dropped_even_if_a_reader_returns_them() -> None:
    result = await _registry().invoke("search_interactions", {}, OTHER_CUSTOMER)
    assert result.records == ()
