"""Which secret references a deployment target can resolve, and how to open its reader (PRP-94).

One table, :data:`SECRET_KINDS`, says which :class:`CredentialReference` kinds have a reader on a
target. The admin write paths (``accepted_kinds``), the pseudonym key and the readers of
``neurosphere_adapters_cloudauth`` all use it, so nothing is stored that cannot be read. Azure
keeps exactly the two kinds it had. ``workload_identity`` is in no set: no consumer takes one.

A reference that lives in an environment variable is a text (:func:`reference_from_text`)::

    https://<vault>.vault.azure.net/secrets/<name>       key_vault_secret (Azure only)
    arn:aws:secretsmanager:<region>:<account>:secret:..  aws_secrets_manager
    projects/<project>/secrets/<secret>/versions/<n>     gcp_secret_manager
    kubernetes:<secret name>/<key>                       kubernetes_secret
    vault:<mount>#<path>#<key>                           vault_kv

Refusals never repeat the text. Vendor-neutral: names no cloud SDK.
"""

from __future__ import annotations

import asyncio
import os
import threading
from collections.abc import Mapping
from concurrent.futures import Future
from typing import TYPE_CHECKING, Final, NoReturn, cast

from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from pydantic import SecretStr, ValidationError

from neurosphere_core.errors import (
    DependencyTransientError,
    InvalidSchemaError,
    NeuroSphereError,
    ValidationIssue,
)
from neurosphere_core.platform._names import DeploymentTarget

if TYPE_CHECKING:
    from neurosphere_core.cloud.settings import Settings
    from neurosphere_core.platform.ports.secrets import SecretReader

__all__ = [
    "REFERENCE_INVALID",
    "SECRET_KINDS",
    "accepted_credential_kinds",
    "deployment_target",
    "open_secret_reader",
    "read_named_secret",
    "read_secret_blocking",
    "reference_from_text",
]

REFERENCE_INVALID: Final = "credential_reference_invalid"

#: Kinds that hold a secret value and have a reader on the target.
SECRET_KINDS: Final[Mapping[DeploymentTarget, frozenset[str]]] = {
    DeploymentTarget.AZURE: frozenset({"key_vault_secret"}),
    DeploymentTarget.AWS: frozenset({"aws_secrets_manager", "kubernetes_secret", "vault_kv"}),
    DeploymentTarget.GCP: frozenset({"gcp_secret_manager", "kubernetes_secret", "vault_kv"}),
    DeploymentTarget.KUBERNETES: frozenset({"kubernetes_secret", "vault_kv"}),
}
_MAX_TEXT: Final = 1024
#: A synchronous composition waits this long for one secret, then fails closed.
BLOCKING_DEADLINE_SECONDS: Final = 30.0


def accepted_credential_kinds(platform: DeploymentTarget | str) -> frozenset[str]:
    """The kinds an admin document may store on ``platform`` (the ``accepted_kinds`` argument)."""
    target = DeploymentTarget(platform)
    if target is DeploymentTarget.AZURE:
        return SECRET_KINDS[target] | {"managed_identity"}
    return SECRET_KINDS[target]


def deployment_target(environ: Mapping[str, str] | None = None) -> DeploymentTarget:
    """``NS_PLATFORM`` alone, for a caller that has no ``Settings`` object. An unknown value raises
    ``ValueError``, as ``Settings`` does."""
    env = os.environ if environ is None else environ
    raw = next((v for k, v in env.items() if k.upper() == "NS_PLATFORM"), "").strip()
    return DeploymentTarget(raw.lower()) if raw else DeploymentTarget.AZURE


def _refuse(detail: str) -> NoReturn:
    raise InvalidSchemaError(
        "credential reference is invalid",
        errors=[ValidationIssue("/credential", detail)],
        reason=REFERENCE_INVALID,
    )


def _members(text: str) -> dict[str, str]:
    if text.startswith("https://"):
        return {"kind": "key_vault_secret", "secret_uri": text}
    if text.startswith("arn:"):
        return {"kind": "aws_secrets_manager", "secret_arn": text}
    if text.startswith("projects/"):
        return {"kind": "gcp_secret_manager", "secret_version_name": text}
    scheme, _, rest = text.partition(":")
    if scheme == "kubernetes":
        name, _, key = rest.partition("/")
        return {
            "kind": "kubernetes_secret",
            "kubernetes_secret_name": name,
            "kubernetes_secret_key": key,
        }
    if scheme == "vault" and rest.count("#") == 2:
        mount, path, key = rest.split("#")
        return {"kind": "vault_kv", "vault_mount": mount, "vault_path": path, "vault_key": key}
    _refuse("not a secret reference")


def reference_from_text(text: str, *, platform: DeploymentTarget | str) -> CredentialReference:
    """``text`` as a reference to a secret ``platform`` can read, else ``invalid_schema``."""
    # Lazy: the admin package imports the stores, which import the auth package.
    from neurosphere_core.admin.connectors.references import parse_credential_reference

    if not text or len(text) > _MAX_TEXT or not text.isascii():
        _refuse("not a secret reference")
    members = _members(text)
    if members["kind"] not in SECRET_KINDS[DeploymentTarget(platform)]:
        _refuse("this kind of secret cannot be read on this platform")
    parse_credential_reference(members, cloud="commercial")
    try:
        return CredentialReference.model_validate(members)
    except ValidationError:
        pass
    _refuse("not a secret reference")


def open_secret_reader(
    settings: Settings, environ: Mapping[str, str] | None = None
) -> SecretReader:
    """The registered ``secret_reader`` of a non-Azure target.

    ``PortUnavailableError`` when the target has none or its settings are refused. Azure keeps the
    Key Vault readers of the services and never comes here.
    """
    from neurosphere_core.platform.registry import BackendContext, BackendRegistry, PortName

    if settings.platform is DeploymentTarget.AZURE:
        raise ValueError("Azure deployments use the Key Vault readers")
    registry = BackendRegistry()
    registry.load_entry_points()
    context = BackendContext(
        settings=settings,
        platform_profile=settings.platform_profile,
        environ=os.environ if environ is None else environ,
    )
    reader = registry.for_target(settings.platform).create(PortName.secret_reader, context)
    return cast("SecretReader", reader)


def read_secret_blocking(reader: SecretReader, reference: CredentialReference) -> SecretStr:
    """One read for a synchronous composition, also while an event loop runs in this thread.

    The read has its own thread and loop. A read that outlives the deadline is abandoned (daemon
    thread) and reported as ``TimeoutError``.
    """
    done: Future[SecretStr] = Future()

    async def read() -> SecretStr:
        return await reader.read(reference)

    def run() -> None:
        try:
            done.set_result(asyncio.run(read()))
        except BaseException as exc:  # handed to the caller below
            done.set_exception(exc)

    threading.Thread(target=run, name="secret-read", daemon=True).start()
    return done.result(timeout=BLOCKING_DEADLINE_SECONDS)


def read_named_secret(
    text: str, settings: Settings, environ: Mapping[str, str] | None = None
) -> SecretStr:
    """The secret ``text`` names, read once through the target's reader (blocking, not Azure).

    ``NeuroSphereError`` with a reason code when it cannot be read; there is no other source.
    """
    reference = reference_from_text(text, platform=settings.platform)
    reader = open_secret_reader(settings, environ)
    try:
        return read_secret_blocking(reader, reference)
    except NeuroSphereError:
        raise
    except Exception:  # noqa: S110 - a timeout; raised below without a chain
        pass
    raise DependencyTransientError("the secret could not be read", reason="credential_unavailable")
