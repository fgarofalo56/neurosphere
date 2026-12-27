"""Opt-in construction of the ingest edge from settings (called from ``main.create``).

``NS_INGEST_PRODUCERS_FILE`` unset: nothing is configured and every ingest route keeps failing
closed with 503 (``ingest_not_configured``). Set: the producer registry (hashes only), the
publisher and the ``IngestService`` are built and attached with ``configure_ingest``.

The publisher follows ``NS_PLATFORM`` (PRP-92): Event Hubs on ``azure``, elsewhere the registered
``event_publisher`` backend. Bad backend settings raise here, so startup fails; the error names
variables and rules, never a value.

The publisher's client is owned by a ``ClientLifetime`` that is closed when the application shuts
down (the lifespan context is wrapped; ``app.py`` has no shutdown hook of its own).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

from fastapi import FastAPI
from neurosphere_core.clients import ClientLifetime, create_eventhub_producer
from neurosphere_core.cloud import Settings
from neurosphere_core.platform.registry import BackendContext, BackendRegistry, PortName
from neurosphere_core.platform.target import DeploymentTarget

from neurosphere_api.ingest.auth import ProducerRegistry, StaticProducerRegistry
from neurosphere_api.ingest.producer_store import (
    LayeredProducerRegistry,
    ProducerStoreSettings,
    StoreProducerRegistry,
)
from neurosphere_api.ingest.publisher import EventHubsPublisher, Publisher
from neurosphere_api.ingest.router import build_service, configure_ingest
from neurosphere_api.ingest.settings import IngestSettings


def _close_on_shutdown(app: FastAPI, lifetime: ClientLifetime) -> None:
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[Any]:
        try:
            async with original(application) as state:
                try:
                    yield state
                finally:
                    await lifetime.aclose()
        finally:
            # A startup that failed before the yield still closes; a second close does nothing.
            await lifetime.aclose()

    app.router.lifespan_context = lifespan


def _event_publisher(
    settings: Settings, conf: IngestSettings, lifetime: ClientLifetime
) -> Publisher:
    """The platform's publisher, owned by ``lifetime``. Neither path builds the other's client."""
    if settings.platform is DeploymentTarget.AZURE:
        producer = create_eventhub_producer(
            settings,
            lifetime=lifetime,
            eventhub_name=conf.eventhub_name,
            namespace=conf.eventhubs_namespace,
        )
        return EventHubsPublisher(producer)
    # The core registry, not the API runtime's: this package is a capture source and may not
    # import the composition root (tests/security/capture_sources).
    registry = BackendRegistry()
    registry.load_entry_points()
    context = BackendContext(
        settings=settings,
        platform_profile=settings.platform_profile,
        environ=os.environ,
        lifetime=lifetime,
    )
    backends = registry.for_target(settings.platform)
    return cast(Publisher, backends.create(PortName.event_publisher, context))


def configure_ingest_from_settings(
    app: FastAPI,
    settings: Settings,
    ingest_settings: IngestSettings | None = None,
    store_settings: ProducerStoreSettings | None = None,
) -> bool:
    """Wire the ingest edge when a producers file or the producer store is configured."""
    conf = ingest_settings or IngestSettings()
    store_conf = store_settings or ProducerStoreSettings()
    if conf.producers_file is None and not store_conf.store:
        return False
    fallback = (
        StaticProducerRegistry.from_file(conf.producers_file)  # fail fast on a bad file
        if conf.producers_file is not None
        else StaticProducerRegistry([])
    )
    registry: ProducerRegistry = fallback
    if store_conf.store:
        store = StoreProducerRegistry()
        registry = LayeredProducerRegistry(store, fallback)
        app.state.ingest_producer_store = store
        app.state.ingest_producer_refresh_seconds = store_conf.refresh_seconds
    lifetime = ClientLifetime()
    publisher = _event_publisher(settings, conf, lifetime)
    service = build_service(settings, conf, publisher, registry=registry)
    configure_ingest(app, service)
    app.state.ingest_lifetime = lifetime
    _close_on_shutdown(app, lifetime)
    return True
