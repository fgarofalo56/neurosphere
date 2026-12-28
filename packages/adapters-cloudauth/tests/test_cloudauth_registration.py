"""What each platform's ports return for its configuration, and what they refuse."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

import pytest
from cloudauth_support import (  # pyright: ignore[reportMissingImports]
    ACCOUNT,
    CANARY,
    ISSUER,
    PROJECT,
    REGION,
    ROLE,
    SUBJECT,
    context,
)
from neurosphere_adapters_cloudauth.keywrap.aws_kms import AwsKmsKeyWrapper
from neurosphere_adapters_cloudauth.keywrap.google_kms import GoogleKmsKeyWrapper
from neurosphere_adapters_cloudauth.keywrap.vault_transit import VaultTransitKeyWrapper
from neurosphere_adapters_cloudauth.reader_set import ReaderSet
from neurosphere_adapters_cloudauth.registration import ApiPort, register
from neurosphere_adapters_cloudauth.tokens.aws import EksCredentials
from neurosphere_adapters_cloudauth.tokens.google import GkeCredentials
from neurosphere_adapters_cloudauth.tokens.kafka import (
    ManagedKafkaToken,
    MskToken,
    ProjectedKafkaToken,
)
from neurosphere_adapters_cloudauth.tokens.providers import (
    GoogleTokenProvider,
    ModelTokenProvider,
    RdsTokenProvider,
    SecretTokenProvider,
)
from neurosphere_adapters_kafka.registration import register as register_kafka
from neurosphere_adapters_objectstore.registration import register as register_objects
from neurosphere_adapters_postgres.registration import register as register_postgres
from neurosphere_api.runtime.backends import ApiPortName
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.clients.lifetime import ClientLifetime
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.auth_hooks import (
    ANALYTICS_POOL,
    DATABRICKS_TOKEN,
    KAFKA_AUTH,
    KEY_WRAPPER,
    OBJECT_STORE_AUTH,
    client_auth,
)
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.ports.secrets import SecretReader
from neurosphere_core.platform.ports.tokens import TokenProvider
from neurosphere_core.platform.registry import BackendContext, BackendRegistry, PortName
from neurosphere_core.platform.secret_refs import SECRET_KINDS

AWS, GCP, K8S = DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES
CREDENTIAL = cast(PortName, ApiPort.credential)
ENVIRON: dict[DeploymentTarget, dict[str, str]] = {
    AWS: {
        "NS_WORKLOAD_IDENTITY": "eks",
        "NS_WORKLOAD_IDENTITY_SUBJECT": ROLE,
        "NS_WORKLOAD_IDENTITY_ISSUER": ISSUER,
        "NS_SECRETS_AWS_REGION": REGION,
        "NS_SECRETS_AWS_ACCOUNTS": ACCOUNT,
        "NS_SECRETS_KEY_WRAP_KEY": (
            f"arn:aws:kms:{REGION}:{ACCOUNT}:key/1234abcd-12ab-34cd-56ef-1234567890ab"
        ),
        "NS_POSTGRES_HOST": f"ns.abc.{REGION}.rds.amazonaws.com",
        "NS_POSTGRES_USER": "ns_app",
        "NS_POSTGRES_DATABASE": "ns",
        "NS_KAFKA_BOOTSTRAP_SERVERS": f"b-1.x.c2.kafka.{REGION}.amazonaws.com:9098",
        "NS_OBJECTSTORE_S3_REGION": REGION,
    },
    GCP: {
        "NS_WORKLOAD_IDENTITY": "gke",
        "NS_WORKLOAD_IDENTITY_SUBJECT": SUBJECT,
        "NS_SECRETS_GCP_PROJECTS": PROJECT,
        "NS_SECRETS_KEY_WRAP_KEY": (
            f"projects/{PROJECT}/locations/global/keyRings/ns/cryptoKeys/content"
        ),
        "NS_POSTGRES_HOST": "10.0.0.5",
        "NS_POSTGRES_USER": f"ns-api@{PROJECT}.iam",
        "NS_POSTGRES_DATABASE": "ns",
        "NS_KAFKA_BOOTSTRAP_SERVERS": (
            f"bootstrap.c.europe-west1.managedkafka.{PROJECT}.cloud.goog:9092"
        ),
    },
    K8S: {
        "NS_WORKLOAD_IDENTITY": "kubernetes",
        "NS_WORKLOAD_IDENTITY_ISSUER": "https://kubernetes.default.svc.cluster.local",
        "NS_SECRETS_K8S_MOUNT_ROOTS": "/mnt/neurosphere",
        "NS_SECRETS_VAULT_ADDRESS": "https://vault.example.test",
        "NS_SECRETS_VAULT_ROLE": "ns-api",
        "NS_SECRETS_VAULT_PATH_PREFIX": "neurosphere",
        "NS_SECRETS_KEY_WRAP_KEY": "transit/content",
        "NS_SECRETS_POSTGRES_PASSWORD_REFERENCE": "kubernetes:db/password",
        "NS_SECRETS_MODEL_TOKEN_REFERENCE": "vault:secret#neurosphere/model#api-key",
        "NS_SECRETS_S3_KEY_ID_REFERENCE": "kubernetes:s3/id",
        "NS_SECRETS_S3_SECRET_KEY_REFERENCE": "kubernetes:s3/secret",
        "NS_POSTGRES_HOST": "db.neurosphere.svc",
        "NS_POSTGRES_USER": "ns_app",
        "NS_POSTGRES_DATABASE": "ns",
        "NS_KAFKA_BOOTSTRAP_SERVERS": "kafka.neurosphere.svc:9093",
        "NS_OBJECTSTORE_S3_ENDPOINT_URL": "https://s3.neurosphere.svc",
        "NS_OBJECTSTORE_S3_REGION": "us-east-1",
    },
}


@dataclass(frozen=True, kw_only=True)
class Context(BackendContext):
    options: dict[str, Any] = field(default_factory=dict)


def _registry() -> BackendRegistry:
    registry = BackendRegistry()
    # The order of entry points is not defined: the hooks are looked up when a port is built.
    for each in (register_kafka, register_objects, register_postgres, register):
        each(registry)
    return registry


def _context(
    target: DeploymentTarget,
    environ: dict[str, str] | None = None,
    *,
    env: str = "prod",
    lifetime: ClientLifetime | None = None,
    **options: Any,
) -> Context:
    base = context(target, ENVIRON[target] if environ is None else environ, env=env)
    return Context(
        settings=base.settings,
        platform_profile=base.platform_profile,
        environ=base.environ,
        lifetime=lifetime,
        options=options,
    )


def _create(target: DeploymentTarget, port: PortName, **kwargs: Any) -> Any:
    return _registry().for_target(target).create(port, _context(target, **kwargs))


def test_azure_gets_nothing_and_the_api_port_name_is_the_apis() -> None:
    view = _registry().for_target(DeploymentTarget.AZURE)
    for port in (PortName.secret_reader, PortName.token_provider, CREDENTIAL, KAFKA_AUTH):
        assert not view.supports(port)
    assert ApiPort.credential.value == ApiPortName.credential.value


@pytest.mark.parametrize(
    ("target", "kinds"),
    [
        (AWS, {"aws_secrets_manager"}),
        (GCP, {"gcp_secret_manager"}),
        (K8S, {"kubernetes_secret", "vault_kv"}),
    ],
)
def test_the_reader_set_holds_the_configured_readers(
    target: DeploymentTarget, kinds: set[str]
) -> None:
    reader = _create(target, PortName.secret_reader)
    assert isinstance(reader, ReaderSet) and isinstance(reader, SecretReader)
    assert reader.kinds == kinds


@pytest.mark.parametrize("target", [AWS, GCP, K8S])
async def test_an_unsupported_or_unconfigured_kind_is_refused(target: DeploymentTarget) -> None:
    reader = _create(target, PortName.secret_reader, environ={})
    assert reader.kinds == frozenset()
    for members in (
        {"kind": "key_vault_secret", "secret_uri": "https://ns-kv.vault.azure.net/secrets/x"},
        {
            "kind": "kubernetes_secret",
            "kubernetes_secret_name": "a",
            "kubernetes_secret_key": "b",
        },
    ):
        with pytest.raises(PortUnavailableError) as caught:
            await reader.read(CredentialReference.model_validate(members))
        assert caught.value.reason == "credential_reference_invalid"


def test_a_reader_set_takes_only_the_platforms_kinds() -> None:
    reader = _create(K8S, PortName.secret_reader)
    with pytest.raises(ValueError, match="azure has no vault_kv"):
        ReaderSet(DeploymentTarget.AZURE, {"vault_kv": reader})
    assert (
        ReaderSet(DeploymentTarget.AZURE, {"key_vault_secret": reader}).kinds
        == (SECRET_KINDS[DeploymentTarget.AZURE])
    )


def test_the_database_sign_in() -> None:
    assert isinstance(_create(AWS, PortName.token_provider), RdsTokenProvider)
    assert isinstance(_create(GCP, PortName.token_provider), GoogleTokenProvider)
    assert isinstance(_create(K8S, PortName.token_provider), SecretTokenProvider)
    named = {**ENVIRON[AWS], "NS_SECRETS_POSTGRES_PASSWORD_REFERENCE": "kubernetes:db/password"}
    assert isinstance(_create(AWS, PortName.token_provider, environ=named), SecretTokenProvider)


def test_the_model_sign_in_accepts_the_builders_options() -> None:
    chain = {"authority": "login.microsoftonline.com", "exclude_environment_credential": True}
    for target, kind in ((AWS, EksCredentials), (GCP, GkeCredentials)):
        assert isinstance(_create(target, CREDENTIAL, **chain), kind)
        assert isinstance(_create(target, CREDENTIAL), kind)
    marker = _create(K8S, CREDENTIAL, **chain)
    assert not hasattr(marker, "get_token")
    provider = _create(K8S, PortName.token_provider, credential=marker)
    assert isinstance(provider, ModelTokenProvider) and isinstance(provider, TokenProvider)
    with pytest.raises(PortUnavailableError) as caught:
        _create(AWS, PortName.token_provider, credential=object())
    assert caught.value.reason == "model_credential_unconfigured"
    with pytest.raises(TypeError, match="managed_identity_client_id"):
        _create(AWS, CREDENTIAL, managed_identity_client_id="x")


def test_bedrock_signs_with_the_credentials_of_the_port() -> None:
    from botocore.credentials import Credentials
    from neurosphere_adapters_models.bedrock import create_bedrock_client

    credentials = _create(AWS, CREDENTIAL)
    assert isinstance(credentials, Credentials)
    client = create_bedrock_client(
        region=REGION,
        endpoint_url=f"https://bedrock-runtime.{REGION}.amazonaws.com",
        credentials=credentials,
    )
    assert client._request_signer._credentials is credentials
    client.close()


@pytest.mark.parametrize(
    ("target", "kafka", "wrapper"),
    [
        (AWS, MskToken, AwsKmsKeyWrapper),
        (GCP, ManagedKafkaToken, GoogleKmsKeyWrapper),
        (K8S, ProjectedKafkaToken, VaultTransitKeyWrapper),
    ],
)
def test_broker_and_key_wrap(
    target: DeploymentTarget, kafka: type[Any], wrapper: type[Any]
) -> None:
    assert isinstance(_create(target, KAFKA_AUTH), kafka)
    assert isinstance(_create(target, KEY_WRAPPER), wrapper)


@pytest.mark.parametrize("target", [AWS, GCP, K8S])
@pytest.mark.parametrize(
    ("port", "reason"),
    [
        (PortName.token_provider, "workload_identity_unconfigured"),
        (CREDENTIAL, "workload_identity_unconfigured"),
        (KAFKA_AUTH, "workload_identity_unconfigured"),
        (OBJECT_STORE_AUTH, "workload_identity_unconfigured"),
        (KEY_WRAPPER, "capture_key_wrap_unavailable"),
        (DATABRICKS_TOKEN, "databricks_credential_unconfigured"),
    ],
)
def test_nothing_is_used_that_was_not_configured(
    target: DeploymentTarget, port: PortName, reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "GOOGLE_APPLICATION_CREDENTIALS"):
        monkeypatch.setenv(name, CANARY)
    monkeypatch.setenv("AWS_ROLE_ARN", ROLE)
    monkeypatch.setenv("AWS_WEB_IDENTITY_TOKEN_FILE", "/tmp/ambient")  # noqa: S108
    with pytest.raises(PortUnavailableError) as caught:
        _create(target, port, environ={})
    assert caught.value.reason == reason


@pytest.mark.parametrize(
    "port", [PortName.secret_reader, PortName.token_provider, CREDENTIAL, KAFKA_AUTH, KEY_WRAPPER]
)
@pytest.mark.parametrize("target", [AWS, GCP, K8S])
def test_every_port_refuses_a_static_credential(target: DeploymentTarget, port: PortName) -> None:
    environ = {**ENVIRON[target], "NS_POSTGRES_PASSWORD": CANARY}
    with pytest.raises(PortUnavailableError) as caught:
        _create(target, port, environ=environ)
    assert caught.value.reason == "static_credential_refused"


@pytest.mark.parametrize("target", [AWS, GCP, K8S])
async def test_the_other_adapters_receive_their_credentials(
    target: DeploymentTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Kafka clients, the bucket client, the pool and the analytics pool outside local."""
    for name, value in ENVIRON[target].items():  # two packages read the process environment
        monkeypatch.setenv(name, value)
    async with ClientLifetime() as lifetime:
        publisher = _create(target, PortName.event_publisher, lifetime=lifetime)
        assert publisher is not None
        _create(target, PortName.siem_sink, lifetime=lifetime)
        _create(target, PortName.event_consumer, lifetime=lifetime)
        # "replay" is not probed, so nothing is contacted.
        store = _create(target, PortName.object_store, lifetime=lifetime, purpose="replay")
        assert store is not None
        catalog = _create(target, PortName.catalog_backend, lifetime=lifetime)
        assert catalog is not None
        factory = _create(target, ANALYTICS_POOL, lifetime=lifetime)
        assert hasattr(await factory(), "acquire")


async def test_kafka_presents_the_hooks_token_and_hides_its_failure() -> None:
    from aiokafka.errors import KafkaConnectionError
    from neurosphere_adapters_kafka.connection import HookTokenProvider

    class Source:
        async def token(self) -> str:
            raise RuntimeError(CANARY)

    with pytest.raises(KafkaConnectionError) as caught:
        await HookTokenProvider(Source()).token()
    assert caught.value.__context__ is None and CANARY not in str(caught.value)


def test_local_containers_need_no_identity() -> None:
    view = _registry().for_target(AWS)
    ctx = _context(AWS, {}, env="local")
    assert client_auth(view, KAFKA_AUTH, ctx) is None
    assert client_auth(view, OBJECT_STORE_AUTH, ctx) is None


def test_the_schema_command_signs_in_like_the_services(monkeypatch: pytest.MonkeyPatch) -> None:
    from neurosphere_adapters_postgres.schema import __main__ as command

    for name, value in ENVIRON[K8S].items():
        monkeypatch.setenv(name, value)
    settings = _context(K8S).settings
    assert isinstance(command._sign_in(settings), SecretTokenProvider)
    assert command._sign_in(_context(DeploymentTarget.AZURE, {}).settings) is None
