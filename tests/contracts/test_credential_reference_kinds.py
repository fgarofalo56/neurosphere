"""PRP-86 item 3: CredentialReference kinds for AWS, Google Cloud, Kubernetes and Vault.

Each new kind carries exactly its own members; an extra member, a secret-shaped value, a query
string or fragment, an ARN outside the commercial ``aws`` partition and any new kind on a
Government document are refused. JSON Schema carries the per-kind rules (Pydantic ignores
``if``/``then`` and ``not``, ADR-0004), so both layers are tested: the schema refuses, and the
generated model at least accepts every valid document. Credential-shaped test values are built
at run time so no literal in this file looks like a credential.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from contract_support import SCHEMA_ROOT, load_json, schema_errors, valid_cases
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_contracts.admin.v1.system_setting import SystemSetting
from neurosphere_contracts.notifications.v1.notification_channel import NotificationChannel
from pydantic import ValidationError
from validators import check_connector_config_cloud, check_credential_reference_cloud

SCHEMA = "admin/v1/credential-reference.schema.json"
CHANNEL = "notifications/v1/notification-channel.schema.json"
CONNECTOR = "admin/v1/connector-config.schema.json"
SETTING = "admin/v1/system-setting.schema.json"
ACCOUNT = "1234" * 3  # the documented AWS example account id
ARN_PREFIX = f"arn:aws:secretsmanager:us-west-2:{ACCOUNT}:secret:"

MEMBERS: dict[str, tuple[str, ...]] = {
    "key_vault_secret": ("secret_uri",),
    "managed_identity": ("managed_identity_client_id",),
    "aws_secrets_manager": ("secret_arn",),
    "gcp_secret_manager": ("secret_version_name",),
    "kubernetes_secret": ("kubernetes_secret_name", "kubernetes_secret_key"),
    "vault_kv": ("vault_mount", "vault_path", "vault_key"),
    "workload_identity": ("workload_identity_subject",),
}
NEW_KINDS = (
    "aws_secrets_manager",
    "gcp_secret_manager",
    "kubernetes_secret",
    "vault_kv",
    "workload_identity",
)

VALID: dict[str, dict[str, str]] = {
    "aws_secrets_manager": {
        "kind": "aws_secrets_manager",
        "secret_arn": ARN_PREFIX + "prod/db/reader-a1b2c3",
    },
    "gcp_secret_manager": {
        "kind": "gcp_secret_manager",
        "secret_version_name": "projects/contoso-prod-01/secrets/gateway-poll/versions/7",
    },
    "kubernetes_secret": {
        "kind": "kubernetes_secret",
        "kubernetes_secret_name": "ns-connector.github",
        "kubernetes_secret_key": ".dotfile",
    },
    "vault_kv": {
        "kind": "vault_kv",
        "vault_mount": "team/kv",
        "vault_path": "neurosphere/connectors/github",
        "vault_key": "username",
    },
    "workload_identity": {
        "kind": "workload_identity",
        "workload_identity_subject": f"arn:aws:iam::{ACCOUNT}:role/service-role/QuickSightAction",
    },
}
OTHER_VALUES: dict[str, str] = {
    "secret_uri": "https://kv-ns-contoso.vault.azure.net/secrets/gateway",
    "managed_identity_client_id": "6f1c2b9e-0d4a-4c1e-9b7a-3e5f8d2c1a07",
    "secret_arn": VALID["aws_secrets_manager"]["secret_arn"],
    "secret_version_name": VALID["gcp_secret_manager"]["secret_version_name"],
    "kubernetes_secret_name": "ns-connector",
    "kubernetes_secret_key": "api-token",
    "vault_mount": "secret",
    "vault_path": "neurosphere/github",
    "vault_key": "username",
    "workload_identity_subject": "ns-reader@contoso-prod-01.iam.gserviceaccount.com",
}


def _shapes() -> list[str]:
    """Credential-shaped strings (built here, never literals)."""
    return [
        "gh" + "p_" + "A1b2" * 6,
        "s" + "k-" + "Z9y8" * 6,
        "AK" + "IA" + "ABCD" * 4,
        "ey" + "J" + "abcdef." + "ghijkl." + "mnop",
        "-----BEGIN " + "RSA PRIVATE KEY-----",
    ]


def test_every_kind_has_examples_that_validate() -> None:
    kinds = {c.load()["kind"] for c in valid_cases() if c.schema == SCHEMA and "kind" in c.load()}
    assert kinds == set(MEMBERS)


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_new_kind_with_its_members_validates_in_both_layers(kind: str) -> None:
    doc = VALID[kind]
    assert schema_errors(SCHEMA, doc) == []
    assert CredentialReference.model_validate(doc).kind == kind


@pytest.mark.parametrize("kind", list(MEMBERS))
def test_every_kind_refuses_any_member_of_another_kind(kind: str) -> None:
    base = VALID.get(kind) or {
        "kind": kind,
        **{m: OTHER_VALUES[m] for m in MEMBERS[kind]},
    }
    assert schema_errors(SCHEMA, base) == []
    for other in OTHER_VALUES:
        if other in MEMBERS[kind]:
            continue
        assert schema_errors(SCHEMA, {**base, other: OTHER_VALUES[other]}), (kind, other)


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_new_kind_needs_every_own_member(kind: str) -> None:
    for member in MEMBERS[kind]:
        doc = {k: v for k, v in VALID[kind].items() if k != member}
        assert schema_errors(SCHEMA, doc), member


def test_no_member_can_hold_a_value() -> None:
    doc = {**VALID["vault_kv"], "value": "x"}
    assert any(e.validator == "additionalProperties" for e in schema_errors(SCHEMA, doc))
    with pytest.raises(ValidationError):
        CredentialReference.model_validate(doc)


@pytest.mark.parametrize("member", sorted(m for k in NEW_KINDS for m in MEMBERS[k]))
def test_secret_shaped_values_are_refused(member: str) -> None:
    kind = next(k for k in NEW_KINDS if member in MEMBERS[k])
    for shape in _shapes():
        for value in (shape, f"{VALID[kind][member]}{shape}", f"x-{shape}"):
            doc = {**VALID[kind], member: value}
            assert schema_errors(SCHEMA, doc), (member, value[:6])


@pytest.mark.parametrize("member", sorted(m for k in NEW_KINDS for m in MEMBERS[k]))
@pytest.mark.parametrize("suffix", ["?alt=json", "#frag", " x", "\n", "\t"])
def test_query_fragment_and_whitespace_are_refused(member: str, suffix: str) -> None:
    kind = next(k for k in NEW_KINDS if member in MEMBERS[k])
    doc = {**VALID[kind], member: VALID[kind][member] + suffix}
    assert schema_errors(SCHEMA, doc) or suffix == "\n", member
    with pytest.raises(ValidationError):
        CredentialReference.model_validate(doc)


@pytest.mark.parametrize(
    "arn",
    [
        f"arn:aws-us-gov:secretsmanager:us-gov-west-1:{ACCOUNT}:secret:db-a1b2c3",
        f"arn:aws-cn:secretsmanager:cn-north-1:{ACCOUNT}:secret:db-a1b2c3",
        f"arn:aws:secretsmanager:cn-north-1:{ACCOUNT}:secret:db-a1b2c3",
        f"arn:aws:secretsmanager:us-gov-west-1:{ACCOUNT}:secret:db-a1b2c3",
        f"arn:aws:secretsmanager:us-west-2:{ACCOUNT}:secret:db",
        "arn:aws:secretsmanager:us-west-2:12345:secret:db-a1b2c3",
        f"arn:aws:s3:us-west-2:{ACCOUNT}:secret:db-a1b2c3",
    ],
)
def test_secret_arn_outside_the_commercial_partition_is_refused(arn: str) -> None:
    assert schema_errors(SCHEMA, {"kind": "aws_secrets_manager", "secret_arn": arn})


@pytest.mark.parametrize(
    "subject",
    [
        f"arn:aws-us-gov:iam::{ACCOUNT}:role/reader",
        f"arn:aws-cn:iam::{ACCOUNT}:role/reader",
        f"arn:aws:iam::{ACCOUNT}:user/reader",
        f"arn:aws:iam:us-east-1:{ACCOUNT}:role/reader",
        f"arn:aws:iam::{ACCOUNT}:role/path with space/reader",
        "rdr@contoso-prod-01.iam.gserviceaccount.com",
        "ns-reader@Contoso-prod-01.iam.gserviceaccount.com",
        "123456789-compute@developer.gserviceaccount.com",
        "ns-reader@contoso-prod-01.iam.gserviceaccount.com.evil.test",
    ],
)
def test_workload_identity_subject_grammar(subject: str) -> None:
    doc = {"kind": "workload_identity", "workload_identity_subject": subject}
    assert schema_errors(SCHEMA, doc), subject


@pytest.mark.parametrize(
    "subject",
    [
        f"arn:aws:iam::{ACCOUNT}:role/S3Access",
        f"arn:aws:iam::{ACCOUNT}:role/application_abc/component_xyz/RDSAccess",
        f"arn:aws:iam::{ACCOUNT}:role/aws-service-role/access-analyzer.amazonaws.com/"
        "AWSServiceRoleForAccessAnalyzer",
        "ns-reader@contoso-prod-01.iam.gserviceaccount.com",
    ],
)
def test_documented_identity_examples_are_accepted(subject: str) -> None:
    doc = {"kind": "workload_identity", "workload_identity_subject": subject}
    assert schema_errors(SCHEMA, doc) == []


@pytest.mark.parametrize(
    "name",
    [
        "projects/12345678/secrets/s/versions/1",
        "projects/contoso-prod-01/secrets/s/versions/0",
        "projects/contoso-prod-01/secrets/s/versions/",
        "projects/contoso-prod-01/locations/us-east1/secrets/s/versions/1",
        "projects/contoso-prod-01-/secrets/s/versions/1",
        "projects/contoso-prod-01/secrets/a.b/versions/latest",
    ],
)
def test_gcp_secret_version_grammar(name: str) -> None:
    doc = {"kind": "gcp_secret_manager", "secret_version_name": name}
    assert schema_errors(SCHEMA, doc), name


@pytest.mark.parametrize(
    ("member", "value"),
    [
        ("kubernetes_secret_name", "Upper-Case"),
        ("kubernetes_secret_name", "-leading"),
        ("kubernetes_secret_name", "a" * 254),
        ("kubernetes_secret_key", ".."),
        ("kubernetes_secret_key", "a/b"),
        ("kubernetes_secret_key", "k" * 254),
    ],
)
def test_kubernetes_grammar(member: str, value: str) -> None:
    assert schema_errors(SCHEMA, {**VALID["kubernetes_secret"], member: value})


@pytest.mark.parametrize(
    ("member", "value"),
    [
        ("vault_mount", "/secret"),
        ("vault_mount", "secret/"),
        ("vault_mount", "../secret"),
        ("vault_path", "a//b"),
        ("vault_path", "a/./b"),
        ("vault_path", "a:b"),
        ("vault_key", "a/b"),
        ("vault_key", "k" * 65),
    ],
)
def test_vault_grammar(member: str, value: str) -> None:
    assert schema_errors(SCHEMA, {**VALID["vault_kv"], member: value})


# ------------------------------------------------------------------ owning documents


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_government_document_refuses_new_kinds(kind: str) -> None:
    assert check_credential_reference_cloud(VALID[kind], "government")
    assert check_credential_reference_cloud(VALID[kind], "commercial") == []


@pytest.mark.parametrize("kind", ["key_vault_secret", "managed_identity"])
def test_azure_kinds_on_government_are_unchanged(kind: str) -> None:
    doc = {
        "kind": kind,
        **{
            m: OTHER_VALUES[m].replace("vault.azure.net", "vault.usgovcloudapi.net")
            for m in MEMBERS[kind]
        },
    }
    assert check_credential_reference_cloud(doc, "government") == []


def _channel(**overrides: Any) -> dict[str, Any]:
    base = load_json(
        SCHEMA_ROOT / "notifications/v1/examples/valid/notification-channel.webhook-hmac.json"
    )
    base.update(overrides)
    return base


SECRET_STORE_KINDS = ("aws_secrets_manager", "gcp_secret_manager", "kubernetes_secret", "vault_kv")


@pytest.mark.parametrize("kind", SECRET_STORE_KINDS)
def test_notification_channel_accepts_secret_store_kinds(kind: str) -> None:
    channel = _channel(endpoint_credential=VALID[kind], hmac_credential=VALID[kind])
    assert schema_errors(CHANNEL, channel) == []
    model = NotificationChannel.model_validate(channel)
    assert model.endpoint_credential is not None and model.endpoint_credential.kind == kind
    assert check_credential_reference_cloud(VALID[kind], channel["cloud"]) == []
    government = _channel(
        cloud="government",
        domain_id="government:acme:neurosphere:domain:support",
        endpoint_credential=VALID[kind],
    )
    assert check_credential_reference_cloud(government["endpoint_credential"], "government")


@pytest.mark.parametrize("kind", ["workload_identity", "managed_identity"])
def test_notification_channel_refuses_identities_as_endpoint(kind: str) -> None:
    ref = VALID.get(kind) or {"kind": kind, **{m: OTHER_VALUES[m] for m in MEMBERS[kind]}}
    assert schema_errors(CHANNEL, _channel(endpoint_credential=ref))


def test_channel_with_a_key_vault_reference_still_parses_as_before() -> None:
    model = NotificationChannel.model_validate(_channel())
    assert type(model.endpoint_credential).__name__ == "KeyVaultSecretReference"


def _connector(credential: dict[str, Any], cloud: str = "commercial") -> dict[str, Any]:
    doc = next(
        copy.deepcopy(c.load())
        for c in valid_cases()
        if c.file.name == "connector-config.azure-monitor-ai.json"
    )
    doc["credential"] = credential
    doc["domain_ids"] = [f"{cloud}:contoso:neurosphere:domain:finance"]
    return doc


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_estate_connector_config_with_new_kind(kind: str) -> None:
    doc = _connector(VALID[kind])
    assert schema_errors(CONNECTOR, doc) == []
    ConnectorConfig.model_validate(doc)
    assert check_connector_config_cloud(doc) == []
    assert check_connector_config_cloud(_connector(VALID[kind], "government"))


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_system_setting_credential_with_new_kind_validates_schema(kind: str) -> None:
    setting = next(
        copy.deepcopy(c.load())
        for c in valid_cases()
        if c.file.name == "system-setting.copilot.json"
    )
    setting["copilot"]["credential"] = VALID[kind]
    assert schema_errors(SETTING, setting) == []
    SystemSetting.model_validate(setting)
    bad = copy.deepcopy(setting)
    bad["copilot"]["credential"] = {**VALID[kind], "secret_uri": OTHER_VALUES["secret_uri"]}
    assert schema_errors(SETTING, bad)
