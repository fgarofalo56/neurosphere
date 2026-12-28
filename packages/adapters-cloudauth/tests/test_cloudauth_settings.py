"""``NS_WORKLOAD_IDENTITY*`` and ``NS_SECRETS_*``: what is accepted, and the static-value guard."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from cloudauth_support import (  # pyright: ignore[reportMissingImports]
    ACCOUNT,
    CANARY,
    ISSUER,
    PROJECT,
    REGION,
    ROLE,
    SUBJECT,
    context,
    error_text,
)
from neurosphere_adapters_cloudauth.guard import check_environment, refuse_static_credentials
from neurosphere_adapters_cloudauth.regions import AWS_REGIONS, GOOGLE_KEY_LOCATIONS
from neurosphere_adapters_cloudauth.settings import CloudAuthSettings, load_cloudauth_settings
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError

AWS, GCP, K8S = DeploymentTarget.AWS, DeploymentTarget.GCP, DeploymentTarget.KUBERNETES
EKS = {
    "NS_WORKLOAD_IDENTITY": "eks",
    "NS_WORKLOAD_IDENTITY_SUBJECT": ROLE,
    "NS_WORKLOAD_IDENTITY_ISSUER": ISSUER,
    "NS_SECRETS_AWS_REGION": REGION,
    "NS_SECRETS_AWS_ACCOUNTS": ACCOUNT,
}
GKE = {
    "NS_WORKLOAD_IDENTITY": "gke",
    "NS_WORKLOAD_IDENTITY_SUBJECT": SUBJECT,
    "NS_SECRETS_GCP_PROJECTS": PROJECT,
}
VAULT = {
    "NS_WORKLOAD_IDENTITY_ISSUER": ISSUER,
    "NS_SECRETS_VAULT_ADDRESS": "https://Vault.example.test:8200/",
    "NS_SECRETS_VAULT_PATH_PREFIX": "neurosphere",
    "NS_SECRETS_VAULT_ROLE": "ns-api",
}


def _load(
    platform: DeploymentTarget, environ: Mapping[str, str], env: str = "prod"
) -> CloudAuthSettings:
    ctx = context(platform, environ, env=env)
    return load_cloudauth_settings(ctx.settings, ctx.environ)


def test_the_configured_identities_and_allowlists() -> None:
    eks = _load(AWS, {**EKS, "ns_secrets_aws_accounts": f"{ACCOUNT}, 210987654321"})
    assert (eks.identity, eks.subject, eks.aws_region) == ("eks", ROLE, REGION)
    gke = _load(GCP, GKE)
    assert (gke.subject, gke.gcp_projects) == (SUBJECT, frozenset({PROJECT}))
    vault = _load(K8S, VAULT).vault
    assert vault is not None
    assert vault.address == "https://vault.example.test:8200"
    assert (vault.mount, vault.audience) == ("secret", "vault")


def test_unset_means_no_identity_and_nothing_allowed() -> None:
    settings = _load(AWS, {})
    assert settings.identity == "none"
    assert not settings.aws_accounts and not settings.k8s_mount_roots and settings.vault is None


@pytest.mark.parametrize(
    ("platform", "base", "change", "variable"),
    [
        (AWS, EKS, {"NS_WORKLOAD_IDENTITY": "gke"}, "NS_WORKLOAD_IDENTITY"),
        (AWS, EKS, {"NS_WORKLOAD_IDENTITY": "azure"}, "NS_WORKLOAD_IDENTITY"),
        (K8S, {}, {"NS_WORKLOAD_IDENTITY": "eks"}, "NS_WORKLOAD_IDENTITY"),
        (AWS, EKS, {"NS_WORKLOAD_IDENTITY_SUBJECT": ""}, "NS_WORKLOAD_IDENTITY_SUBJECT"),
        (AWS, EKS, {"NS_WORKLOAD_IDENTITY_SUBJECT": SUBJECT}, "NS_WORKLOAD_IDENTITY_SUBJECT"),
        (
            AWS,
            EKS,
            {"NS_WORKLOAD_IDENTITY_SUBJECT": ROLE.replace("arn:aws:", "arn:aws-us-gov:")},
            "NS_WORKLOAD_IDENTITY_SUBJECT",
        ),
        (AWS, EKS, {"NS_WORKLOAD_IDENTITY_ISSUER": ""}, "NS_WORKLOAD_IDENTITY_ISSUER"),
        (AWS, EKS, {"NS_WORKLOAD_IDENTITY_ISSUER": "http://x.test"}, "NS_WORKLOAD_IDENTITY_ISSUER"),
        (AWS, EKS, {"NS_SECRETS_AWS_REGION": "us-gov-west-1"}, "NS_SECRETS_AWS_REGION"),
        (AWS, EKS, {"NS_SECRETS_AWS_REGION": "eu-west-1.evil.test"}, "NS_SECRETS_AWS_REGION"),
        (AWS, EKS, {"NS_SECRETS_AWS_ACCOUNTS": "*"}, "NS_SECRETS_AWS_ACCOUNTS"),
        (GCP, GKE, {"NS_WORKLOAD_IDENTITY_SUBJECT": "default"}, "NS_WORKLOAD_IDENTITY_SUBJECT"),
        (GCP, GKE, {"NS_SECRETS_GCP_PROJECTS": "a/b"}, "NS_SECRETS_GCP_PROJECTS"),
        (K8S, {}, {"NS_WORKLOAD_IDENTITY": "kubernetes"}, "NS_WORKLOAD_IDENTITY_ISSUER"),
        (K8S, VAULT, {"NS_SECRETS_VAULT_ROLE": ""}, "NS_SECRETS_VAULT_ROLE"),
        (K8S, VAULT, {"NS_SECRETS_VAULT_PATH_PREFIX": ""}, "NS_SECRETS_VAULT_PATH_PREFIX"),
        (K8S, VAULT, {"NS_SECRETS_VAULT_PATH_PREFIX": "a/../b"}, "NS_SECRETS_VAULT_PATH_PREFIX"),
        (K8S, VAULT, {"NS_SECRETS_VAULT_AUTH": "token"}, "NS_SECRETS_VAULT_AUTH"),
        *(
            (K8S, VAULT, {"NS_SECRETS_VAULT_ADDRESS": address}, "NS_SECRETS_VAULT_ADDRESS")
            for address in (
                "http://vault.example.test",
                "https://vault.example.test/v1",
                "https://vault.example.test?x=1",
                "https://vault.example.test#x",
                "https://user@vault.example.test",
                "https://good.test\\@evil.test",
                "https://",
                "https://vault.example.test:port",
            )
        ),
        *(
            (K8S, {}, {"NS_SECRETS_K8S_MOUNT_ROOTS": root}, "NS_SECRETS_K8S_MOUNT_ROOTS")
            for root in (
                "/",
                "/etc",
                "relative/dir",
                "/mnt/../etc/ns",
                "/proc/self",
                "/var/run/secrets",
                "/run/secrets/kubernetes.io",
                "/var/run/secrets/kubernetes.io/serviceaccount",
                "/var/run/secrets/neurosphere",
                "/run/secrets/neurosphere/vault",
                "/mnt/ok,/var/run/secrets/eks.amazonaws.com",
            )
        ),
        (
            AWS,
            EKS,
            {"NS_SECRETS_POSTGRES_PASSWORD_REFERENCE": "projects/p/secrets/s/versions/1"},
            "NS_SECRETS_POSTGRES_PASSWORD_REFERENCE",
        ),
        (
            K8S,
            {},
            {"NS_SECRETS_S3_KEY_ID_REFERENCE": "kubernetes:s3/id"},
            "NS_SECRETS_S3_KEY_ID_REFERENCE",
        ),
    ],
)
def test_a_refused_setting_names_the_variable_and_not_the_value(
    platform: DeploymentTarget, base: dict[str, str], change: dict[str, str], variable: str
) -> None:
    with pytest.raises(PortUnavailableError) as caught:
        _load(platform, {**base, **change})
    assert caught.value.reason == "cloudauth_config"
    assert str(caught.value).startswith(f"{variable} ")
    for value in change.values():
        assert len(value) < 8 or value not in error_text(caught.value)


def test_a_plain_http_vault_is_for_local_only() -> None:
    environ = {**VAULT, "NS_SECRETS_VAULT_ADDRESS": "http://127.0.0.1:28200"}
    vault = _load(K8S, environ, env="local").vault
    assert vault is not None and vault.address == "http://127.0.0.1:28200"


def _pasted() -> dict[str, str]:
    return {
        "NS_POSTGRES_USER": "-----BEGIN " + "PRIVATE KEY-----" + CANARY,
        "NS_KAFKA_CLIENT_ID": "AKIA" + "A" * 16,
        "NS_KAFKA_BOOTSTRAP_SERVERS": f"kafka://user:{CANARY}@broker.test:9092",
        "NS_SECRETS_VAULT_ROLE": "eyJhbGci." + "eyJzdWIi." + CANARY,
    }


@pytest.mark.parametrize(
    "name",
    [
        "NS_POSTGRES_PASSWORD",
        "ns_postgres_password",
        "NS_POSTGRES_DSN",
        "NS_KAFKA_SASL_PASSWORD",
        "NS_KAFKA_SSL_KEY",
        "NS_OBJECTSTORE_S3_SECRET_ACCESS_KEY",
        "NS_AWS_ACCESS_KEY_ID",
        "NS_VAULT_TOKEN",
        "NS_SECRETS_VAULT_TOKEN",
        "NS_GOOGLE_APPLICATION_CREDENTIALS",
    ],
)
@pytest.mark.parametrize("platform", [AWS, GCP, K8S])
def test_a_static_credential_is_refused_outside_local(
    platform: DeploymentTarget, name: str
) -> None:
    ctx = context(platform, {name: CANARY})
    with pytest.raises(PortUnavailableError) as caught:
        load_cloudauth_settings(ctx.settings, ctx.environ)
    assert caught.value.reason == "static_credential_refused"
    assert name.upper() in str(caught.value)
    assert CANARY not in error_text(caught.value)
    local = context(platform, {name: CANARY}, env="local")
    check_environment(local.settings, local.environ)


@pytest.mark.parametrize("name", sorted(_pasted()))
def test_a_credential_pasted_into_another_setting_is_refused(name: str) -> None:
    ctx = context(K8S, {name: _pasted()[name]})
    with pytest.raises(PortUnavailableError) as caught:
        check_environment(ctx.settings, ctx.environ)
    assert caught.value.reason == "static_credential_refused"
    assert _pasted()[name] not in error_text(caught.value)


def test_references_and_identifiers_are_not_credentials() -> None:
    ctx = context(
        AWS,
        {
            **EKS,
            "NS_SECRETS_KEY_WRAP_KEY": f"arn:aws:kms:{REGION}:{ACCOUNT}:key/x",
            "NS_SECRETS_POSTGRES_PASSWORD_REFERENCE": "kubernetes:db/password",
            "NS_AUTH_PSEUDONYM_KEY_REFERENCE": "kubernetes:auth/key",
        },
    )
    check_environment(ctx.settings, ctx.environ)


def test_the_guard_for_named_values() -> None:
    prod, local = context(AWS, {}), context(AWS, {}, env="local")
    refuse_static_credentials(prod.settings, NS_POSTGRES_PASSWORD=None)
    refuse_static_credentials(local.settings, NS_POSTGRES_PASSWORD=CANARY)
    with pytest.raises(PortUnavailableError) as caught:
        refuse_static_credentials(prod.settings, NS_POSTGRES_PASSWORD=CANARY)
    assert CANARY not in error_text(caught.value)


def test_the_region_lists_match_the_capability_matrix() -> None:
    data = Path(__file__).resolve().parents[3] / "packages/core/neurosphere_core/capabilities/data"
    rows: list[dict[str, Any]] = yaml.safe_load((data / "aws_platform.yaml").read_text("utf-8"))
    secrets = {row["region"] for row in rows if row["service"] == "secrets_manager"}
    assert secrets and secrets == AWS_REGIONS & secrets
    google: list[dict[str, Any]] = yaml.safe_load((data / "gcp_platform.yaml").read_text("utf-8"))
    assert {row["region"] for row in google if row["service"] == "gke"} <= GOOGLE_KEY_LOCATIONS
    assert not any(region.startswith(("us-gov-", "cn-")) for region in AWS_REGIONS)
