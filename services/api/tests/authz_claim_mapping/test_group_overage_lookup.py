"""Issue #331: the opt-in Microsoft Graph lookup for a token with a group overage. No network."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from authz.authz_helpers import (  # pyright: ignore[reportMissingImports]
    ALICE,
    AUDIENCE,
    CUSTOMER,
    TENANT,
    FakeClock,
    dev_issuer,
    make_validator,
    pseudonymizer,
)
from neurosphere_api.authz.claim_audit import (
    GROUPS_UNRESOLVED_OPERATION,
    ClaimGrantAuditObserver,
)
from neurosphere_api.authz.group_overage import (
    FAILURE_SECONDS,
    MAX_GROUP_IDS,
    MAX_RESPONSE_BYTES,
    GraphGroupResolver,
)
from neurosphere_core.audit import AuditRepository, InMemoryAuditStore
from neurosphere_core.audit.chains import domain_audit_chain_id
from neurosphere_core.auth.jwt import VerifiedClaims
from neurosphere_core.auth.scope import (
    InMemoryPolicyRepository,
    NoRevocationCheck,
    ScopeDerivation,
    ScopeDerivationConfig,
    ScopeDeriver,
    customer_control_domain_id,
    parse_claim_role_mapping,
)
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.errors import DependencyTransientError
from runtime_api.runtime_helpers import (  # pyright: ignore[reportMissingImports]
    builders_with_stubs,
    compose,
    configure_auth_env,
    configured_overrides,
)

FINANCE = "commercial:contoso:catalog:domain:finance"
GROUP = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"
OTHER = "4f2504e0-4f89-41d3-9a0c-0305e82c3302"
CHAIN = domain_audit_chain_id(CUSTOMER, customer_control_domain_id("commercial", CUSTOMER))
CANARY = "canary-bearer"
EVIL = "https://graph.evil.example/v1.0/users/x/getMemberObjects"
OVERAGE = {"_claim_names": {"groups": "src1"}, "_claim_sources": {"src1": {"endpoint": EVIL}}}
MAPPING = json.dumps(
    {
        "tenant_id": TENANT,
        "audience": AUDIENCE,
        "entries": [
            {
                "id": "group-viewers",
                "claim": "groups",
                "value": GROUP,
                "role": "viewer",
                "domains": [FINANCE],
                "customer_control": False,
            },
            {
                "id": "app-analysts",
                "claim": "roles",
                "value": "analyst",
                "role": "analyst",
                "domains": [FINANCE],
                "customer_control": False,
            },
        ],
    }
)


class _Credential:
    def __init__(self) -> None:
        self.scopes: list[str] = []
        self.error: Exception | None = None

    async def get_token(self, *scopes: str) -> Any:
        self.scopes.extend(scopes)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(token=CANARY)


class World:
    def __init__(
        self,
        answer: Callable[[httpx.Request], httpx.Response],
        cloud: CloudName = CloudName.COMMERCIAL,
    ) -> None:
        self.clock = FakeClock()
        self.requests: list[httpx.Request] = []
        self.answer = answer
        self.credential = _Credential()
        self.audit = AuditRepository(InMemoryAuditStore())

        def handle(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return self.answer(request)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
        self.resolver = GraphGroupResolver(client, self.credential, cloud=cloud, clock=self.clock)
        self.deriver = ScopeDeriver(
            ScopeDerivationConfig(
                cloud=CloudName.COMMERCIAL, tenant_id=TENANT, customer_id=CUSTOMER
            ),
            policy_repository=InMemoryPolicyRepository(),
            pseudonymizer=pseudonymizer(),
            revocation_checker=NoRevocationCheck(),
            clock=self.clock,
            claim_mapping=parse_claim_role_mapping(MAPPING),
            claim_grant_observer=ClaimGrantAuditObserver(lambda: self.audit),
            allow_dev_issuer=True,
            group_resolver=self.resolver,
        )

    async def claims(self, extra: dict[str, Any] | None = None, **mint: Any) -> VerifiedClaims:
        raw = dev_issuer().mint(
            audience=AUDIENCE,
            object_id=ALICE,
            now=self.clock.now,
            scopes=["access_as_user"],
            extra=OVERAGE if extra is None else extra,
            **mint,
        )
        return await make_validator(self.clock).authenticate(f"Bearer {raw}")

    async def derive(self, claims: VerifiedClaims) -> ScopeDerivation:
        return await self.deriver.derive(claims)

    async def records(self) -> list[tuple[str, str, str | None]]:
        found = await self.audit.read_range(CHAIN, limit=100)
        return [
            (r.operation, r.outcome.result, r.outcome.detail)
            for r in found
            if r.outcome is not None
        ]


def _ids(*ids: str, **extra: Any) -> Callable[[httpx.Request], httpx.Response]:
    return lambda _: httpx.Response(200, json={"value": list(ids), **extra})


def _entries(derivation: ScopeDerivation) -> list[str]:
    return [grant.entry_id for grant in derivation.claim_grants]


async def test_a_looked_up_group_applies_its_entry() -> None:
    world = World(_ids(OTHER, GROUP.upper()))
    derivation = await world.derive(await world.claims())
    assert _entries(derivation) == ["group-viewers"]
    assert derivation.groups_resolved is True
    (request,) = world.requests
    assert (request.method, str(request.url)) == (
        "POST",
        f"https://graph.microsoft.com/v1.0/users/{ALICE}/getMemberObjects",
    )
    assert json.loads(request.content) == {"securityEnabledOnly": False}
    assert request.headers["authorization"] == f"Bearer {CANARY}"
    assert world.credential.scopes == ["https://graph.microsoft.com/.default"]
    assert [r[0] for r in await world.records()] == ["identity.claim_role_applied"]


async def test_government_asks_only_the_government_host() -> None:
    world = World(_ids(GROUP), CloudName.GOVERNMENT)
    await world.derive(await world.claims())
    assert {r.url.host for r in world.requests} == {"graph.microsoft.us"}
    assert world.credential.scopes == ["https://graph.microsoft.us/.default"]


async def test_membership_elsewhere_grants_nothing() -> None:
    world = World(_ids(OTHER))
    derivation = await world.derive(await world.claims())
    assert (_entries(derivation), derivation.groups_resolved) == ([], True)
    assert await world.records() == []


async def test_graph_is_not_asked_without_an_overage_or_for_an_app() -> None:
    world = World(_ids(GROUP))
    await world.derive(await world.claims({"groups": [OTHER]}))
    await world.derive(await world.claims({**OVERAGE, "idtyp": "app"}))
    assert world.requests == []


def _raise(_: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("canary detail")


FAILURES: list[tuple[str, Callable[[httpx.Request], httpx.Response]]] = [
    ("graph_unavailable", _raise),
    ("graph_unavailable", lambda _: httpx.Response(503)),
    ("graph_unavailable", lambda _: httpx.Response(302, headers={"Location": EVIL})),
    ("graph_forbidden", lambda _: httpx.Response(403)),
    ("graph_result_invalid", lambda _: httpx.Response(200, content=b"no json")),
    ("graph_result_invalid", lambda _: httpx.Response(200, json=[GROUP])),
    ("graph_result_invalid", lambda _: httpx.Response(200, json={"value": [GROUP, 7]})),
    ("graph_result_incomplete", _ids(GROUP, **{"@odata.nextLink": EVIL})),
    ("graph_result_too_large", _ids(GROUP, *(["x"] * MAX_GROUP_IDS))),
    (
        "graph_result_too_large",
        lambda _: httpx.Response(200, content=b" " * (MAX_RESPONSE_BYTES + 1)),
    ),
]


@pytest.mark.parametrize(("reason", "answer"), FAILURES)
async def test_a_failed_lookup_applies_no_group_entry_and_is_audited_once(
    caplog: pytest.LogCaptureFixture,
    reason: str,
    answer: Callable[[httpx.Request], httpx.Response],
) -> None:
    caplog.set_level(logging.DEBUG)
    world = World(answer)
    claims = await world.claims(roles=["analyst"])
    for _ in range(3):
        derivation = await world.derive(claims)
        assert _entries(derivation) == ["app-analysts"]  # what needs no group still applies
        assert derivation.groups_resolved is False
    records = await world.records()
    assert [r for r in records if r[0] == GROUPS_UNRESOLVED_OPERATION] == [
        (GROUPS_UNRESOLVED_OPERATION, "failed", reason)
    ]
    assert len(world.requests) == 1  # the failure is remembered for a while
    assert "evil" not in {r.url.host for r in world.requests}
    for secret in (CANARY, GROUP):
        assert secret not in caplog.text
        assert secret not in repr(records)


async def test_no_managed_identity_token_is_a_failed_lookup() -> None:
    world = World(_ids(GROUP))
    world.credential.error = RuntimeError("canary detail")
    assert _entries(await world.derive(await world.claims())) == []
    assert (await world.records())[0][2] == "graph_token_unavailable"
    assert world.requests == []


async def test_answers_are_kept_per_token_and_failures_for_a_minute() -> None:
    world = World(lambda _: httpx.Response(503))
    claims = await world.claims()
    assert _entries(await world.derive(claims)) == []
    world.answer = _ids(GROUP)
    world.clock.advance(FAILURE_SECONDS - 1)
    assert _entries(await world.derive(claims)) == []
    world.clock.advance(1)
    assert _entries(await world.derive(claims)) == ["group-viewers"]
    await world.derive(claims)
    assert len(world.requests) == 2
    # A new token of the same person is a new question: the group is gone, so is the role.
    world.answer = _ids(OTHER)
    assert _entries(await world.derive(await world.claims())) == []
    assert len(world.requests) == 3


async def test_parallel_requests_with_one_token_ask_once() -> None:
    world = World(_ids(GROUP))
    claims = await world.claims()
    found = await asyncio.gather(
        *(world.resolver.mapped_groups(claims, frozenset({GROUP})) for _ in range(8))
    )
    assert found == [frozenset({GROUP})] * 8
    assert len(world.requests) == 1


async def test_a_hung_graph_is_a_failed_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("neurosphere_api.authz.group_overage.LOOKUP_SECONDS", 0.05)
    world = World(_ids(GROUP))

    async def hang(*_: str) -> Any:
        await asyncio.sleep(30)

    monkeypatch.setattr(world.credential, "get_token", hang)
    claims = await world.claims()
    with pytest.raises(DependencyTransientError) as refused:
        await world.resolver.mapped_groups(claims, frozenset({GROUP}))
    assert refused.value.reason == "graph_timeout"


# ------------------------------------------------------------------------------- composition


def _composed(monkeypatch: pytest.MonkeyPatch, env: str, **auth: str) -> Any:
    monkeypatch.setattr(
        "neurosphere_api.runtime.compose.refuse_overrides_outside_local", lambda *_: None
    )
    configure_auth_env(
        monkeypatch,
        PSEUDONYM_KEY="k" * 40,
        PSEUDONYM_KEY_REFERENCE="https://ns-test-kv.vault.azure.net/secrets/pseudonym",
        **auth,
    )
    monkeypatch.setenv("NS_AUTH_ROLE_MAPPINGS", MAPPING)
    clock = FakeClock()
    settings = Settings(env=env, cloud=CloudName.COMMERCIAL)  # pyright: ignore[reportArgumentType]
    return compose(
        configured_overrides(clock), builders=builders_with_stubs(), clock=clock, settings=settings
    )


@pytest.mark.parametrize(("value", "on"), [("", False), ("deny", False), ("graph", True)])
def test_it_is_off_unless_the_deployment_asks_for_it(
    monkeypatch: pytest.MonkeyPatch, value: str, on: bool
) -> None:
    composed = _composed(monkeypatch, "prod", GROUPS_OVERAGE=value)
    assert composed.registry.get("authz").state == "ok", composed.registry.get("authz")
    resolver = composed.app.state.authz.scope_source._group_resolver
    assert isinstance(resolver, GraphGroupResolver) is on


@pytest.mark.parametrize(
    ("env", "auth", "reason"),
    [
        ("local", {"GROUPS_OVERAGE": "graph"}, "groups_overage_local_unsupported"),
        ("prod", {"GROUPS_OVERAGE": "always"}, "auth_settings_invalid"),
        ("prod", {"GRAPH_CLIENT_ID": "not-a-guid"}, "auth_settings_invalid"),
    ],
)
def test_an_unusable_setting_fails_authz(
    monkeypatch: pytest.MonkeyPatch, env: str, auth: dict[str, str], reason: str
) -> None:
    status = _composed(monkeypatch, env, **auth).registry.get("authz")
    assert (status.state, status.reason) == ("failed", reason)
