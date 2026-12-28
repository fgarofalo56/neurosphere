"""Entry-point registration for the objectstore adapters.

``object_store`` (option ``purpose``) is S3 on AWS and Kubernetes and Google Cloud Storage on GCP.
Nothing is registered on Azure. Neither importing nor registering loads a vendor SDK.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.auth_hooks import OBJECT_STORE_AUTH, client_auth
from neurosphere_core.platform.registry import PortName

if TYPE_CHECKING:
    from neurosphere_core.platform.registry import BackendContext, BackendRegistry, Backends

__all__ = ["register"]


def _object_store(backend: Literal["s3", "gcs"], ctx: BackendContext, backends: Backends) -> object:
    # The API and worker contexts carry ``options``; this package imports neither.
    options: Mapping[str, Any] = getattr(ctx, "options", {})
    for key in sorted(options):
        if key != "purpose":
            raise TypeError(f"unknown option {key!r} for object_store; allowed: ['purpose']")
    if ctx.lifetime is None:
        raise TypeError("an object store needs a ClientLifetime")
    from neurosphere_adapters_objectstore.factory import build_object_store

    store = build_object_store(
        backend,
        str(options.get("purpose")),
        environ=ctx.environ,
        env=ctx.settings.env,
        credentials=client_auth(backends, OBJECT_STORE_AUTH, ctx),
    )
    return ctx.lifetime.register(store)


def register(registry: BackendRegistry) -> None:
    """Register the object store of every target that has no Blob Storage."""
    backends: tuple[tuple[DeploymentTarget, Literal["s3", "gcs"]], ...] = (
        (DeploymentTarget.AWS, "s3"),
        (DeploymentTarget.KUBERNETES, "s3"),
        (DeploymentTarget.GCP, "gcs"),
    )
    for target, backend in backends:
        view = registry.for_target(target)  # a live view: later registrations are visible
        registry.register(
            target, PortName.object_store, partial(_object_store, backend, backends=view)
        )
