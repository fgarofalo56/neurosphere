"""The Entra identity estate connector (PRP-118 item 3).

Per run: ask the identity projection (``extras["identity_targets"]``) which run-as identities are
in scope, read ONLY those identities' objects and assignments from Microsoft Graph and ARM on the
deployment's own cloud, and hand one ``IdentityObservation`` per identity to the projection
(``extras["identity_sink"]``). An identity never reached is reported ``not_collected`` with a
reason, never as "no entitlements". The connector holds no store client and writes nothing else.

Credentials: a managed identity only (``ctx.tokens``). A missing or other credential, or a token
refusal, makes every identity ``not_collected`` with ``connector_credential_unavailable``. A
token is a ``SecretValue``; nothing here logs, stores or raises a token, header or body.
"""

from __future__ import annotations

import re
from typing import Any, Final

from neurosphere_connector import (
    EstateConnector,
    RunContext,
    RunResult,
    TokenRefusedError,
)
from neurosphere_connector.health import CoverageReport
from neurosphere_connector.vault import SecretValue
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest
from neurosphere_core.catalog.identity.observations import (
    MAX_ENTITLEMENTS_PER_IDENTITY,
    EntitlementObservation,
    IdentityObservation,
    IdentitySurface,
    ObservedGrantKind,
)
from neurosphere_core.catalog.identity.ports import (
    EXTRA_IDENTITY_SINK,
    EXTRA_IDENTITY_TARGETS,
    MAX_TARGETS_PER_RUN,
    IdentityObservationSink,
    IdentityTarget,
    IdentityTargetSource,
)
from neurosphere_core.errors import RateLimitedError

from neurosphere_connector_entra_identity.client import Budget, BudgetExhaustedError
from neurosphere_connector_entra_identity.hosts import CLOUD_HOSTS, CloudHosts, cloud_of
from neurosphere_connector_entra_identity.readers import (
    ReadOutcome,
    lookup_object_id,
    read_app_role_assignments,
    read_arm_role_assignments,
    read_delegated_grants,
    read_directory_roles,
)

__all__ = [
    "CREDENTIAL_UNAVAILABLE",
    "MAX_ARM_SCOPES",
    "MAX_REQUESTS_PER_RUN",
    "EntraIdentityConnector",
    "parse_arm_scopes",
]

CREDENTIAL_UNAVAILABLE: Final = "connector_credential_unavailable"
RATE_LIMITED: Final = "rate_limited"
BUDGET_EXHAUSTED: Final = "run_budget_exhausted"
LOOKUP_UNSUPPORTED: Final = "identity_lookup_unsupported"
SURFACE_NOT_ENABLED: Final = "surface_not_enabled"
TRUNCATED: Final = "entitlements_truncated"
BINDING_MISSING: Final = "binding_unavailable"
SETTINGS_INVALID: Final = "connector_settings_invalid"
MAX_ARM_SCOPES: Final = 16
MAX_REQUESTS_PER_RUN: Final = 2000
_ARM_SCOPE: Final = re.compile(
    r"^(/subscriptions/[A-Za-z0-9._-]{1,128}(/resourceGroups/[A-Za-z0-9._()-]{1,90})?"
    r"|/providers/Microsoft\.Management/managementGroups/[A-Za-z0-9._()-]{1,90})$"
)


def parse_arm_scopes(raw: object) -> tuple[str, ...]:
    """Comma-separated subscription, resource group or management group ids; at most
    ``MAX_ARM_SCOPES``. Anything else raises ``ValueError`` (a config error, not a partial run)."""
    if raw is None or raw == "":
        return ()
    if not isinstance(raw, str):
        raise ValueError("arm_scopes must be a string")
    scopes = tuple(dict.fromkeys(s.strip().rstrip("/") for s in raw.split(",") if s.strip()))
    if len(scopes) > MAX_ARM_SCOPES or not all(_ARM_SCOPE.fullmatch(s) for s in scopes):
        raise ValueError("arm_scopes holds an unsupported scope")
    return scopes


def _setting(ctx: RunContext, key: str) -> Any:
    raw: Any = ctx.config.settings.get(key)
    return getattr(raw, "root", raw)


def _flag(ctx: RunContext, key: str) -> bool:
    return _setting(ctx, key) is True


class EntraIdentityConnector(EstateConnector):
    def __init__(self, manifest: ConnectorManifest) -> None:
        super().__init__()
        self._manifest = manifest

    @property
    def manifest(self) -> ConnectorManifest:
        return self._manifest

    async def collect(self, ctx: RunContext) -> RunResult:
        source = ctx.extras.get(EXTRA_IDENTITY_TARGETS)
        sink = ctx.extras.get(EXTRA_IDENTITY_SINK)
        if not isinstance(source, IdentityTargetSource) or not isinstance(
            sink, IdentityObservationSink
        ):
            return RunResult(reason=BINDING_MISSING)
        cloud = cloud_of(ctx.config.domain_ids[0].root)
        if cloud is None:
            return RunResult(reason="connector_cloud_unsupported")
        hosts = CLOUD_HOSTS[cloud]
        targets = list(await source.targets())[:MAX_TARGETS_PER_RUN]
        now = ctx.clock()

        async def skip_all(rest: list[IdentityTarget], reason: str) -> None:
            for target in rest:
                await sink.record(
                    IdentityObservation(
                        identity_id=target.identity_id,
                        collection="not_collected",
                        reason=reason,
                        observed_at=now,
                    )
                )

        try:
            arm_scopes = parse_arm_scopes(_setting(ctx, "arm_scopes"))
        except ValueError:
            await skip_all(targets, SETTINGS_INVALID)
            return RunResult(reason=SETTINGS_INVALID)
        credential = ctx.config.credential
        if credential is None or credential.kind != "managed_identity":
            await skip_all(targets, CREDENTIAL_UNAVAILABLE)
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)
        try:
            graph_token = await ctx.tokens.get(hosts.graph_scope)
            arm_token = await ctx.tokens.get(hosts.arm_scope) if arm_scopes else None
        except TokenRefusedError:
            await skip_all(targets, CREDENTIAL_UNAVAILABLE)
            return RunResult(reason=CREDENTIAL_UNAVAILABLE)

        budget = Budget(MAX_REQUESTS_PER_RUN)
        answered = partial = 0
        for index, target in enumerate(targets):
            try:
                obs = await self._one(
                    ctx, hosts, target, graph_token, arm_token, arm_scopes, budget
                )
            except RateLimitedError:
                await skip_all(targets[index:], RATE_LIMITED)
                return RunResult(
                    coverage=_coverage(len(targets), answered, True), reason=RATE_LIMITED
                )
            except BudgetExhaustedError:
                await skip_all(targets[index:], BUDGET_EXHAUSTED)
                return RunResult(coverage=_coverage(len(targets), answered, True))
            await sink.record(obs)
            if obs.collection in ("collected", "partial"):
                answered += 1
            partial += obs.collection != "collected"
        return RunResult(coverage=_coverage(len(targets), answered, partial > 0))

    async def _one(
        self,
        ctx: RunContext,
        hosts: CloudHosts,
        target: IdentityTarget,
        graph_token: SecretValue,
        arm_token: SecretValue | None,
        arm_scopes: tuple[str, ...],
        budget: Budget,
    ) -> IdentityObservation:
        now = ctx.clock()

        def outcome(collection: Any, reason: str | None, **more: Any) -> IdentityObservation:
            return IdentityObservation(
                identity_id=target.identity_id,
                collection=collection,
                reason=reason,
                observed_at=now,
                **more,
            )

        if target.client_id is None:
            return outcome("not_collected", LOOKUP_UNSUPPORTED)
        object_id, reason = await lookup_object_id(
            ctx.http, hosts.graph, target.client_id, graph_token, budget
        )
        if object_id is None:
            return outcome("not_collected", reason)

        reads: list[tuple[ObservedGrantKind, ReadOutcome | None]] = [
            (
                "app_role_assignment",
                await read_app_role_assignments(
                    ctx.http, hosts.graph, object_id, graph_token, budget
                ),
            ),
            (
                "delegated_permission_grant",
                await read_delegated_grants(ctx.http, hosts.graph, object_id, graph_token, budget)
                if _flag(ctx, "include_delegated_grants")
                else None,
            ),
            (
                "directory_role",
                await read_directory_roles(ctx.http, hosts.graph, object_id, graph_token, budget)
                if _flag(ctx, "include_directory_roles")
                else None,
            ),
            (
                "azure_role_assignment",
                await read_arm_role_assignments(
                    ctx.http, hosts.arm, arm_scopes, object_id, arm_token, budget
                )
                if arm_token is not None
                else None,
            ),
        ]
        entitlements: list[EntitlementObservation] = []
        complete: set[ObservedGrantKind] = set()
        first_reason: str | None = None
        disabled = False
        for kind, read in reads:
            if read is None:
                disabled = True
                continue
            entitlements.extend(read.entitlements)
            if read.complete:
                complete.add(kind)
            elif first_reason is None:
                first_reason = read.reason or TRUNCATED
        surfaces: list[IdentitySurface] = []
        if "app_role_assignment" in complete:
            surfaces.append("directory")
        if "azure_role_assignment" in complete:
            surfaces.append("azure_rbac")
        truncated = len(entitlements) > MAX_ENTITLEMENTS_PER_IDENTITY
        if truncated:
            # Over the cap: nothing ends this run, since what was cut off is unknown.
            entitlements = entitlements[:MAX_ENTITLEMENTS_PER_IDENTITY]
            complete.clear()
            first_reason = first_reason or TRUNCATED
        if not complete and first_reason is not None and not entitlements:
            return outcome("not_collected", first_reason)
        if first_reason is None and not disabled:
            collection, reason = "collected", None
        else:
            collection, reason = "partial", first_reason or SURFACE_NOT_ENABLED
        return outcome(
            collection,
            reason,
            surfaces=tuple(surfaces),
            complete_kinds=frozenset(complete),
            entitlements=tuple(entitlements),
            truncated=truncated,
        )


def _coverage(expected: int, answered: int, partial: bool) -> CoverageReport:
    return CoverageReport(
        expected_sources=expected, answered_sources=min(answered, expected), partial=partial
    )
