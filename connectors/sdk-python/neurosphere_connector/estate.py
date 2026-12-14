"""Estate connector base class, run context and run result (PRP-117).

``EstateConnector.collect(ctx)`` is called by the generic ``connector_runner`` worker role once per
interval. It reads from the vendor through ``ctx.http`` (egress guarded to the descriptor's
``allowed_hosts``) and writes only through the runner-provided sinks. Unknown coverage or lag is
None, never 0. Content capture is off here: ``content_mode`` can only be ``"off"``.
"""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_contracts.connectors.v1.connector_manifest import ConnectorManifest
from pydantic import BaseModel, ConfigDict, Field

from neurosphere_connector.connector import BaseConnector
from neurosphere_connector.health import Clock, CoverageReport, FreshnessReport, utc_now
from neurosphere_connector.sinks import (
    EventSink,
    InventorySink,
    NoTokens,
    Pseudonymizer,
    TokenSource,
    UsageSink,
)
from neurosphere_connector.vault import CredentialBroker

if TYPE_CHECKING:
    import httpx

__all__ = ["EstateConnector", "NotBuiltConnector", "RunContext", "RunResult"]


class RunResult(BaseModel):
    """Outcome of one ``collect`` call.

    ``reason`` is a stable machine code (``rate_limited``), never prose, exception text or
    vendor output: the runner stores it and the Coverage page shows it.
    ``watermark`` becomes the next run's ``RunContext.since``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    coverage: CoverageReport = Field(default_factory=CoverageReport)
    freshness: FreshnessReport = Field(default_factory=FreshnessReport)
    watermark: datetime | None = None
    reason: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,63}$")


@dataclass(frozen=True)
class RunContext:
    """Everything a connector may use during one run; built by the runner."""

    config: ConnectorConfig
    credentials: CredentialBroker
    http: httpx.AsyncClient
    usage: UsageSink
    inventory: InventorySink
    events: EventSink
    pseudonymize: Pseudonymizer
    clock: Clock
    content_mode: Literal["off"] = "off"
    since: datetime | None = None
    extras: Mapping[str, object] = field(default_factory=dict)
    #: Managed-identity tokens for the scopes the descriptor declares (clarification 19). Last and
    #: defaulted so existing constructions keep working; the default refuses every request.
    tokens: TokenSource = field(default_factory=NoTokens)

    def __post_init__(self) -> None:
        if self.content_mode != "off":
            raise ValueError("content_mode can only be 'off' here")


class EstateConnector(BaseConnector):
    """A read connector scheduled by the connector runner."""

    @abstractmethod
    async def collect(self, ctx: RunContext) -> RunResult:
        """Run once. Raise for failure (the runner records a reason code, never the text)."""


class NotBuiltConnector(EstateConnector):
    """Scaffold connector: reports ``not_built`` and touches nothing.

    The human-readable reason is the descriptor's ``not_built_reason``.
    """

    def __init__(
        self,
        manifest: ConnectorManifest,
        *,
        credentials: CredentialBroker | None = None,
        clock: Clock = utc_now,
    ) -> None:
        super().__init__(credentials=credentials, clock=clock)
        self._manifest = manifest

    @property
    def manifest(self) -> ConnectorManifest:
        return self._manifest

    async def collect(self, ctx: RunContext) -> RunResult:
        return RunResult(reason="not_built")
