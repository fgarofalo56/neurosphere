"""Entry-point registration: secret readers and the deployment's identity, off Azure.

Every factory validates the whole configuration first (static credentials are refused there) and
uses only the mechanism it names. Nothing is contacted while a port is built. Importing and
registering loads no vendor SDK.

* ``secret_reader``: a :class:`~neurosphere_adapters_cloudauth.reader_set.ReaderSet`;
* ``token_provider``: without options, the database sign-in the PostgreSQL package asks for; with
  the option ``credential``, which the copilot builder passes, the model endpoint's token source;
* ``api_credential``: the identity object a client library takes (botocore or ``google.auth``);
* the ``platform.auth_hooks`` keys for Kafka, buckets, key wrap and Databricks.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final, cast

from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.auth_hooks import (
    DATABRICKS_TOKEN,
    KAFKA_AUTH,
    KEY_WRAPPER,
    OBJECT_STORE_AUTH,
)
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.registry import BackendContext, PortName

from neurosphere_adapters_cloudauth.errors import IDENTITY_UNCONFIGURED

if TYPE_CHECKING:
    from neurosphere_core.platform.ports.secrets import SecretReader
    from neurosphere_core.platform.registry import BackendRegistry

    from neurosphere_adapters_cloudauth.settings import CloudAuthSettings
    from neurosphere_adapters_cloudauth.tokens.aws import EksCredentials
    from neurosphere_adapters_cloudauth.tokens.metadata import GkeIdentity
    from neurosphere_adapters_cloudauth.vault import VaultSession

__all__ = ["TARGETS", "ApiPort", "register"]

TARGETS: Final = (DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES)


class ApiPort(StrEnum):
    """``ApiPortName`` value of ``neurosphere_api.runtime.backends``; a test pins it."""

    credential = "api_credential"


#: What the API builders pass on Azure. They choose an Entra authority and chain; there is one
#: identity here, so they are accepted and not used.
_AZURE_ONLY_OPTIONS: Final = ("authority", "exclude_environment_credential")


def _options(ctx: BackendContext, allowed: Collection[str], what: str) -> Mapping[str, Any]:
    options: Mapping[str, Any] = getattr(ctx, "options", {})
    for key in sorted(options):
        if key not in allowed:
            raise TypeError(f"unknown option {key!r} for {what}; allowed: {sorted(allowed)}")
    return options


def _settings(ctx: BackendContext) -> CloudAuthSettings:
    from neurosphere_adapters_cloudauth.settings import load_cloudauth_settings

    return load_cloudauth_settings(ctx.settings, ctx.environ)


def _unconfigured(what: str) -> PortUnavailableError:
    return PortUnavailableError(IDENTITY_UNCONFIGURED, f"no identity is configured for {what}")


# -- identities ------------------------------------------------------------------------------------


def _eks(settings: CloudAuthSettings) -> EksCredentials:
    from neurosphere_adapters_cloudauth.settings import EKS_AUDIENCE, EKS_TOKEN_FILE
    from neurosphere_adapters_cloudauth.tokens.aws import eks_credentials
    from neurosphere_adapters_cloudauth.tokens.projected import ProjectedToken

    if settings.identity != "eks" or not settings.subject or not settings.aws_region:
        raise _unconfigured("AWS")
    token = ProjectedToken(EKS_TOKEN_FILE, audience=EKS_AUDIENCE, issuer=settings.issuer or "")
    return eks_credentials(settings.subject, settings.aws_region, token)


def _gke(settings: CloudAuthSettings) -> GkeIdentity:
    from neurosphere_adapters_cloudauth.tokens.metadata import GkeIdentity

    if settings.identity != "gke" or not settings.subject:
        raise _unconfigured("Google Cloud")
    return GkeIdentity(settings.subject)


def _vault_session(settings: CloudAuthSettings) -> VaultSession:
    from neurosphere_adapters_cloudauth.settings import VAULT_TOKEN_FILE
    from neurosphere_adapters_cloudauth.tokens.projected import ProjectedToken
    from neurosphere_adapters_cloudauth.vault import VaultSession

    vault = settings.vault
    if vault is None:
        raise _unconfigured("Vault")
    token = ProjectedToken(VAULT_TOKEN_FILE, audience=vault.audience, issuer=settings.issuer or "")
    return VaultSession(vault.address, vault.role, token)


# -- secrets ---------------------------------------------------------------------------------------


def _readers(settings: CloudAuthSettings) -> SecretReader:
    """The readers whose identity and allowlist are configured; the others refuse."""
    from neurosphere_adapters_cloudauth.reader_set import ReaderSet

    found: dict[str, SecretReader] = {}
    if settings.identity == "eks" and settings.aws_accounts and settings.aws_region:
        from neurosphere_adapters_cloudauth.readers.aws import AwsSecretsManagerReader

        found["aws_secrets_manager"] = AwsSecretsManagerReader(
            _eks(settings), accounts=settings.aws_accounts, region=settings.aws_region
        )
    if settings.identity == "gke" and settings.gcp_projects:
        from neurosphere_adapters_cloudauth.readers.gcp import GcpSecretManagerReader

        found["gcp_secret_manager"] = GcpSecretManagerReader(
            _gke(settings), projects=settings.gcp_projects
        )
    if settings.k8s_mount_roots:
        from neurosphere_adapters_cloudauth.readers.kubernetes import KubernetesSecretFileReader

        found["kubernetes_secret"] = KubernetesSecretFileReader(settings.k8s_mount_roots)
    if settings.vault is not None:
        from neurosphere_adapters_cloudauth.readers.vault import VaultKvReader

        found["vault_kv"] = VaultKvReader(
            _vault_session(settings),
            mount=settings.vault.mount,
            path_prefix=settings.vault.path_prefix,
        )
    return ReaderSet(settings.platform, found)


def _secret_reader(ctx: BackendContext) -> object:
    _options(ctx, (), "secret_reader")
    return _readers(_settings(ctx))


# -- tokens ----------------------------------------------------------------------------------------


def _database_provider(ctx: BackendContext, settings: CloudAuthSettings) -> object:
    """The referenced password when one is named, else the platform's IAM sign-in."""
    from neurosphere_adapters_cloudauth.tokens import providers

    if settings.postgres_reference is not None:
        return providers.SecretTokenProvider(_readers(settings), settings.postgres_reference)
    if settings.identity == "eks" and settings.aws_region:
        return providers.rds_provider(
            _eks(settings),
            ctx.environ,
            region=settings.aws_region,
            role=settings.subject or "",
        )
    if settings.identity == "gke":
        return providers.GoogleTokenProvider(_gke(settings))
    raise _unconfigured("the database")


def _model_provider(settings: CloudAuthSettings) -> object:
    from neurosphere_adapters_cloudauth.tokens import providers

    google = secret = None
    if settings.identity == "gke":
        google = providers.GoogleTokenProvider(_gke(settings))
    if settings.model_reference is not None:
        secret = providers.SecretTokenProvider(_readers(settings), settings.model_reference)
    return providers.ModelTokenProvider(google, secret)


def _token_provider(ctx: BackendContext) -> object:
    options = _options(ctx, ("credential",), "token_provider")
    settings = _settings(ctx)
    if "credential" in options:
        return _model_provider(settings)
    return _database_provider(ctx, settings)


class _ReferenceOnly:
    """The identity object of a deployment whose model endpoint takes a referenced secret. It has
    no method that yields a token, so a client that expects an identity cannot use it."""

    async def close(self) -> None:
        return None


def _identity_object(settings: CloudAuthSettings) -> object:
    if settings.identity == "eks":
        return _eks(settings)
    if settings.identity == "gke":
        from neurosphere_adapters_cloudauth.tokens.google import GkeCredentials
        from neurosphere_adapters_cloudauth.tokens.metadata import CLOUD_PLATFORM

        return GkeCredentials(_gke(settings), CLOUD_PLATFORM)
    raise _unconfigured("this client")


def _credential(ctx: BackendContext) -> object:
    _options(ctx, _AZURE_ONLY_OPTIONS, "api_credential")
    settings = _settings(ctx)
    if settings.identity in ("eks", "gke"):
        return _identity_object(settings)
    if settings.model_reference is not None:
        return _ReferenceOnly()
    raise _unconfigured("this client")


def _databricks_token(ctx: BackendContext) -> object:
    from neurosphere_adapters_cloudauth.tokens import providers

    _options(ctx, (), "databricks_token")
    settings = _settings(ctx)
    if settings.databricks_reference is None:
        raise PortUnavailableError(
            "databricks_credential_unconfigured",
            "NS_SECRETS_DATABRICKS_TOKEN_REFERENCE is not set",
        )
    return providers.bearer(
        providers.SecretTokenProvider(_readers(settings), settings.databricks_reference)
    )


# -- clients of the other adapter packages ---------------------------------------------------------


def _kafka_auth(ctx: BackendContext) -> object:
    from neurosphere_adapters_cloudauth.tokens import kafka

    _options(ctx, (), "kafka_auth")
    settings = _settings(ctx)
    if settings.identity == "eks" and settings.aws_region:
        kafka.check_brokers(ctx.environ, kafka.MskToken.broker_suffixes(settings.aws_region))
        return kafka.MskToken(
            _eks(settings), region=settings.aws_region, role=settings.subject or ""
        )
    if settings.identity == "gke":
        suffixes = kafka.ManagedKafkaToken.broker_suffixes(settings.gcp_projects)
        kafka.check_brokers(ctx.environ, suffixes)
        return kafka.ManagedKafkaToken(_gke(settings))
    if settings.identity == "kubernetes":
        from neurosphere_adapters_cloudauth.settings import KAFKA_TOKEN_FILE
        from neurosphere_adapters_cloudauth.tokens.projected import ProjectedToken

        source = ProjectedToken(KAFKA_TOKEN_FILE, audience="kafka", issuer=settings.issuer or "")
        return kafka.ProjectedKafkaToken(source)
    raise _unconfigured("Kafka")


def _object_store_auth(ctx: BackendContext) -> object:
    _options(ctx, (), "object_store_auth")
    settings = _settings(ctx)
    if settings.s3_references is None or settings.platform is DeploymentTarget.GCP:
        return _identity_object(settings)
    from neurosphere_core.platform.secret_refs import read_secret_blocking

    from neurosphere_adapters_cloudauth.tokens.aws import referenced_credentials

    key_id, secret_key = settings.s3_references

    def read() -> tuple[str, str]:
        pair = [
            read_secret_blocking(_readers(settings), reference).get_secret_value()
            for reference in (key_id, secret_key)
        ]
        return pair[0], pair[1]

    return referenced_credentials(read)


def _key_wrapper(ctx: BackendContext) -> object:
    _options(ctx, (), "key_wrapper")
    settings = _settings(ctx)
    key = settings.key_wrap_key
    if key is None:
        raise PortUnavailableError(
            "capture_key_wrap_unavailable", "NS_SECRETS_KEY_WRAP_KEY is not set"
        )
    if settings.identity == "eks" and settings.aws_region:
        from neurosphere_adapters_cloudauth.keywrap.aws_kms import AwsKmsKeyWrapper

        return AwsKmsKeyWrapper(
            key,
            _eks(settings),
            accounts=settings.aws_accounts,
            region=settings.aws_region,
        )
    if settings.identity == "gke":
        from neurosphere_adapters_cloudauth.keywrap.google_kms import GoogleKmsKeyWrapper

        return GoogleKmsKeyWrapper(key, _gke(settings), projects=settings.gcp_projects)
    if settings.platform is DeploymentTarget.KUBERNETES and settings.vault is not None:
        from neurosphere_adapters_cloudauth.keywrap.vault_transit import VaultTransitKeyWrapper

        return VaultTransitKeyWrapper(key, _vault_session(settings))
    raise PortUnavailableError(
        "capture_key_wrap_unavailable", "no key service is configured on this platform"
    )


_FACTORIES: Final[Mapping[PortName, Callable[[BackendContext], object]]] = {
    PortName.secret_reader: _secret_reader,
    PortName.token_provider: _token_provider,
    # The registry keys on the string value, so an API name shares the table.
    cast(PortName, ApiPort.credential): _credential,
    KAFKA_AUTH: _kafka_auth,
    OBJECT_STORE_AUTH: _object_store_auth,
    KEY_WRAPPER: _key_wrapper,
    DATABRICKS_TOKEN: _databricks_token,
}


def register(registry: BackendRegistry) -> None:
    """Register the readers and identities of every target but Azure, which keeps its own."""
    for target in TARGETS:
        for port, factory in _FACTORIES.items():
            registry.register(target, port, factory)
