"""PRP-86 item 3: parsing and checking the new credential-reference kinds in core.

Pydantic ignores the schema's per-kind ``if``/``then`` and ``not`` rules (ADR-0004), so core
repeats them: exact members, the identifier grammar, known credential formats, the commercial
``aws`` partition, Azure kinds only on Government, and ``accepted_kinds`` (default Azure only).
"""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.admin.connectors.references import (
    ALL_KINDS,
    AZURE_KINDS,
    AwsSecretRef,
    GcpSecretVersionRef,
    KubernetesSecretRef,
    VaultKvRef,
    WorkloadIdentityRef,
    check_credential_reference,
    parse_credential_reference,
)
from neurosphere_core.errors import InvalidSchemaError

from .kinds_fixtures import ACCOUNT, NEW_REFERENCES, credential_shaped

NEW_KINDS = tuple(NEW_REFERENCES)


def test_kind_sets() -> None:
    assert frozenset({"key_vault_secret", "managed_identity"}) == AZURE_KINDS
    assert ALL_KINDS == AZURE_KINDS | set(NEW_KINDS)


def test_parsed_parts() -> None:
    aws = parse_credential_reference(NEW_REFERENCES["aws_secrets_manager"], cloud="commercial")
    assert aws == AwsSecretRef("aws", "us-west-2", ACCOUNT, "prod/db/reader-a1b2c3")
    gcp = parse_credential_reference(NEW_REFERENCES["gcp_secret_manager"], cloud="commercial")
    assert gcp == GcpSecretVersionRef("contoso-prod-01", "gateway-poll", "latest")
    k8s = parse_credential_reference(NEW_REFERENCES["kubernetes_secret"], cloud="commercial")
    assert k8s == KubernetesSecretRef("ns-connector-github", "api-token")
    vault = parse_credential_reference(NEW_REFERENCES["vault_kv"], cloud=None)
    assert vault == VaultKvRef("secret", "neurosphere/connectors/github", "username")
    role = parse_credential_reference(NEW_REFERENCES["workload_identity"], cloud="commercial")
    assert isinstance(role, WorkloadIdentityRef) and role.provider == "aws_iam_role"
    account = parse_credential_reference(
        {
            "kind": "workload_identity",
            "workload_identity_subject": "ns-reader@contoso-prod-01.iam.gserviceaccount.com",
        },
        cloud="commercial",
    )
    assert isinstance(account, WorkloadIdentityRef)
    assert account.provider == "gcp_service_account"


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_repr_never_prints_the_reference(kind: str) -> None:
    parsed = parse_credential_reference(NEW_REFERENCES[kind], cloud="commercial")
    assert repr(parsed).endswith("(...)")


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_default_accepted_kinds_refuse_every_new_kind(kind: str) -> None:
    with pytest.raises(InvalidSchemaError) as caught:
        check_credential_reference(NEW_REFERENCES[kind], "commercial")
    assert caught.value.reason == "credential_kind_not_enabled"


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_enabled_kind_is_checked_and_returned(kind: str) -> None:
    model = check_credential_reference(NEW_REFERENCES[kind], "commercial", accepted_kinds=ALL_KINDS)
    assert isinstance(model, CredentialReference) and model.kind == kind


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_government_refuses_new_kinds_even_when_enabled(kind: str) -> None:
    with pytest.raises(InvalidSchemaError) as caught:
        check_credential_reference(NEW_REFERENCES[kind], "government", accepted_kinds=ALL_KINDS)
    assert caught.value.reason == "credential_kind_not_enabled"


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_extra_member_of_another_kind_is_refused(kind: str) -> None:
    # Pydantic accepts this (the per-kind rule is an if/then); core must refuse it.
    other = "vault_key" if kind != "vault_kv" else "secret_arn"
    value = "username" if other == "vault_key" else NEW_REFERENCES["aws_secrets_manager"][other]
    ref = {**NEW_REFERENCES[kind], other: value}
    CredentialReference.model_validate(ref)
    with pytest.raises(InvalidSchemaError) as caught:
        check_credential_reference(ref, "commercial", accepted_kinds=ALL_KINDS)
    assert caught.value.reason == "credential_reference_invalid"


@pytest.mark.parametrize("kind", ["key_vault_secret", "managed_identity"])
def test_azure_kind_with_a_new_member_is_refused(kind: str) -> None:
    ref: dict[str, Any] = (
        {"kind": kind, "secret_uri": "https://ns-kv.vault.azure.net/secrets/producer"}
        if kind == "key_vault_secret"
        else {"kind": kind, "managed_identity_client_id": "6c1d2e3f-4a5b-4c6d-8e7f-90a1b2c3d4e5"}
    )
    check_credential_reference(ref, "commercial")
    with pytest.raises(InvalidSchemaError):
        check_credential_reference({**ref, "vault_key": "username"}, "commercial")


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_missing_member_is_refused(kind: str) -> None:
    ref = dict(NEW_REFERENCES[kind])
    ref.pop(next(k for k in ref if k != "kind"))
    with pytest.raises(InvalidSchemaError):
        parse_credential_reference(ref, cloud="commercial")


@pytest.mark.parametrize("kind", ["vault_kv", "kubernetes_secret"])
def test_credential_shaped_values_are_refused_without_echo(kind: str) -> None:
    member = "vault_key" if kind == "vault_kv" else "kubernetes_secret_key"
    for shape in credential_shaped():
        ref = {**NEW_REFERENCES[kind], member: shape}
        with pytest.raises(InvalidSchemaError) as caught:
            parse_credential_reference(ref, cloud="commercial")
        assert shape not in str(caught.value)
        assert all(shape not in (issue.detail or "") for issue in caught.value.errors or ())


@pytest.mark.parametrize(
    "arn",
    [
        f"arn:aws-us-gov:secretsmanager:us-gov-west-1:{ACCOUNT}:secret:db-a1b2c3",
        f"arn:aws-cn:secretsmanager:cn-north-1:{ACCOUNT}:secret:db-a1b2c3",
        f"arn:aws:secretsmanager:cn-north-1:{ACCOUNT}:secret:db-a1b2c3",
        f"arn:aws:secretsmanager:us-west-2:{ACCOUNT}:secret:db-a1b2c3?versionStage=x",
        f"arn:aws:secretsmanager:us-west-2:{ACCOUNT}:secret:db-a1b2c3#x",
        f"arn:aws:secretsmanager:us-west-2:{ACCOUNT}:secret:db-a1b2c3\n",
    ],
)
def test_secret_arn_refusals(arn: str) -> None:
    with pytest.raises(InvalidSchemaError):
        parse_credential_reference(
            {"kind": "aws_secrets_manager", "secret_arn": arn}, cloud="commercial"
        )


@pytest.mark.parametrize(
    "subject",
    [
        f"arn:aws-us-gov:iam::{ACCOUNT}:role/reader",
        f"arn:aws-cn:iam::{ACCOUNT}:role/reader",
        "ns-reader@contoso-prod-01.iam.gserviceaccount.com.evil.test",
        "ns-reader@contoso-prod-01.iam.gserviceaccount.com\n",
    ],
)
def test_workload_identity_refusals(subject: str) -> None:
    with pytest.raises(InvalidSchemaError):
        parse_credential_reference(
            {"kind": "workload_identity", "workload_identity_subject": subject},
            cloud="commercial",
        )


@pytest.mark.parametrize(
    ("member", "value"),
    [
        ("vault_path", "neurosphere/../connectors"),
        ("vault_path", "a//b"),
        ("vault_mount", "."),
        ("vault_key", "a/b"),
    ],
)
def test_vault_path_refusals(member: str, value: str) -> None:
    with pytest.raises(InvalidSchemaError):
        parse_credential_reference(
            {**NEW_REFERENCES["vault_kv"], member: value}, cloud="commercial"
        )


def test_unknown_kind_is_refused() -> None:
    with pytest.raises(InvalidSchemaError):
        parse_credential_reference({"kind": "plaintext", "value": "x"}, cloud="commercial")
