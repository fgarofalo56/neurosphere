"""Credential references of connector configuration (PRP-42, PRP-86): checked, never resolved here.

A connector holds a pointer to its credential, never the credential (A7): an Azure Key Vault
secret URI on the deployment's own cloud, the client id of a user-assigned managed identity, or
(PRP-86, for the platforms of ADR-0010) an AWS Secrets Manager secret ARN, a Google Secret
Manager secret version name, a Kubernetes Secret name and key, a Vault KV v2 mount, path and key,
or a workload identity (AWS IAM role ARN or Google service-account email). This module checks
the shape of a reference and parses it into its parts; reading the secret is the worker's job
(``neurosphere_workers.connector_config``; the non-Azure readers are PRP-94's).

Every kind carries exactly its own members. :func:`check_credential_reference` refuses a kind
outside ``accepted_kinds`` (default :data:`AZURE_KINDS`, so the wider enum cannot be stored before
a reader exists) with reason ``credential_kind_not_enabled``; a Government cloud accepts the
Azure kinds only. The PRP-86 identifiers follow the provider identifier documentation observed
on 2026-12-21 and cited in ``admin/v1/credential-reference.schema.json``: only the commercial
``aws`` partition is accepted, and no member may match a known credential format.

The vault host is compared as DNS labels with a fixed suffix (``vault.azure.net`` for Commercial,
``vault.usgovcloudapi.net`` for Government): ``evil-vault.azure.net`` and
``vault.azure.net.evil.test`` are refused because their label tails differ, not because of a
substring test. A URI with userinfo, a port, a query or a fragment is refused.

Every refusal is ``invalid_schema`` with a pointer and a value-free message: the reference is
never echoed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal, NoReturn
from urllib.parse import urlsplit

from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from pydantic import ValidationError

from neurosphere_core.admin.models import (
    ALL_KINDS,
    AZURE_KINDS,
    CREDENTIAL_KIND_MEMBERS,
    CloudName,
)
from neurosphere_core.errors import InvalidSchemaError, ValidationIssue

__all__ = [
    "ALL_KINDS",
    "AZURE_KINDS",
    "AwsSecretRef",
    "GcpSecretVersionRef",
    "KeyVaultSecretRef",
    "KubernetesSecretRef",
    "ManagedIdentityRef",
    "ParsedReference",
    "VaultKvRef",
    "WorkloadIdentityRef",
    "check_credential_reference",
    "key_vault_labels",
    "parse_credential_reference",
    "parse_key_vault_secret",
]

#: DNS-label tail of a vault host, per cloud (compared as labels, never as a substring).
_VAULT_LABELS: Final[Mapping[str, tuple[str, ...]]] = {
    "commercial": ("vault", "azure", "net"),
    "government": ("vault", "usgovcloudapi", "net"),
}
POINTER: Final = "/credential"
KIND_NOT_ENABLED: Final = "credential_kind_not_enabled"

# Printable ASCII without space, '#', '/', ':' and '?': the bound used where the provider
# documentation states no character rule (see the schema descriptions).
_SAFE: Final = r"""[!"$-.0-9;->@-~]"""
_AWS_SECRET_ARN: Final = re.compile(
    r"arn:(?P<partition>[a-z0-9-]{1,32}):secretsmanager:"
    r"(?P<region>[a-z]{2}-[a-z]+-[0-9]{1,2}):(?P<account>[0-9]{12}):secret:"
    rf"(?P<name>[A-Za-z0-9/_+=.@-]{{1,512}}-{_SAFE}{{6}})"
)
_GCP_PROJECT: Final = r"[a-z][a-z0-9-]{4,28}[a-z0-9]"
_GCP_SECRET_VERSION: Final = re.compile(
    rf"projects/(?P<project>{_GCP_PROJECT})/secrets/(?P<secret>[A-Za-z0-9_-]{{1,255}})"
    r"/versions/(?P<version>latest|[1-9][0-9]{0,18})"
)
_K8S_NAME: Final = re.compile(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?")
_K8S_KEY: Final = re.compile(r"[A-Za-z0-9._-]{1,253}")
_VAULT_SEGMENT: Final = rf"{_SAFE}{{1,64}}"
_VAULT_MOUNT: Final = re.compile(rf"{_VAULT_SEGMENT}(/{_VAULT_SEGMENT}){{0,7}}")
_VAULT_PATH: Final = re.compile(rf"{_VAULT_SEGMENT}(/{_VAULT_SEGMENT}){{0,15}}")
_VAULT_KEY: Final = re.compile(_VAULT_SEGMENT)
_IAM_ROLE_ARN: Final = re.compile(
    r"arn:(?P<partition>[a-z0-9-]{1,32}):iam::[0-9]{12}:role/"
    r"([A-Za-z0-9+=,.@_-]{1,512}/)*[A-Za-z0-9_+=,.@-]{1,64}"
)
_GCP_SERVICE_ACCOUNT: Final = re.compile(
    rf"[a-z][a-z0-9-]{{4,28}}[a-z0-9]@{_GCP_PROJECT}\.iam\.gserviceaccount\.com"
)
_MAX_LENGTH: Final[Mapping[str, int]] = {
    "secret_arn": 1024,
    "secret_version_name": 512,
    "kubernetes_secret_name": 253,
    "kubernetes_secret_key": 253,
    "vault_mount": 256,
    "vault_path": 512,
    "vault_key": 64,
    "workload_identity_subject": 1024,
}
#: Known credential formats (mirrors the schema ``not`` lists): a member that matches one is
#: refused, so a secret pasted into a reference field is never stored.
_CREDENTIAL_FORMATS: Final = re.compile(
    "|".join(
        (
            r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----",
            r"eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*",
            r"(AKIA|ASIA)[A-Z0-9]{16}",
            r"(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})",
            r"sk-[A-Za-z0-9_-]{20,}",
            r"(AccountKey|SharedAccessKey)=[A-Za-z0-9+/]{8,}",
            r"sig=[A-Za-z0-9%+/=]{20,}",
            r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:]+:[^\s/@]+@",
        )
    )
)
_DOT_SEGMENT: Final = re.compile(r"(^|/)\.{1,2}(/|$)")


@dataclass(frozen=True, slots=True)
class KeyVaultSecretRef:
    """The parts of a Key Vault secret URI. ``host`` is lower-case; ``version`` is optional."""

    host: str
    name: str
    version: str | None

    def __repr__(self) -> str:  # never print the vault or secret name
        return "KeyVaultSecretRef(...)"


@dataclass(frozen=True, slots=True)
class ManagedIdentityRef:
    """A managed identity: a user-assigned one by client id (an identifier, not a credential),
    or the workload's system-assigned one when ``client_id`` is None."""

    client_id: str | None

    def __repr__(self) -> str:
        return "ManagedIdentityRef(...)"


@dataclass(frozen=True, slots=True)
class AwsSecretRef:
    """An AWS Secrets Manager secret ARN; ``partition`` is always ``aws``. ``name`` keeps the
    six-character suffix Secrets Manager appends."""

    partition: str
    region: str
    account_id: str
    name: str

    def __repr__(self) -> str:
        return "AwsSecretRef(...)"


@dataclass(frozen=True, slots=True)
class GcpSecretVersionRef:
    """A Google Secret Manager secret version; ``version`` is a number or ``latest``."""

    project: str
    secret: str
    version: str

    def __repr__(self) -> str:
        return "GcpSecretVersionRef(...)"


@dataclass(frozen=True, slots=True)
class KubernetesSecretRef:
    """A key of a Secret in the workload's own namespace."""

    name: str
    key: str

    def __repr__(self) -> str:
        return "KubernetesSecretRef(...)"


@dataclass(frozen=True, slots=True)
class VaultKvRef:
    """A field of a Vault KV v2 secret; the Vault address is deployment configuration."""

    mount: str
    path: str
    key: str

    def __repr__(self) -> str:
        return "VaultKvRef(...)"


@dataclass(frozen=True, slots=True)
class WorkloadIdentityRef:
    """The identity a workload assumes: an AWS IAM role ARN or a Google service-account email."""

    subject: str
    provider: Literal["aws_iam_role", "gcp_service_account"]

    def __repr__(self) -> str:
        return "WorkloadIdentityRef(...)"


ParsedReference = (
    KeyVaultSecretRef
    | ManagedIdentityRef
    | AwsSecretRef
    | GcpSecretVersionRef
    | KubernetesSecretRef
    | VaultKvRef
    | WorkloadIdentityRef
)


def key_vault_labels(cloud: str) -> tuple[str, ...]:
    """The label tail every vault host of ``cloud`` ends with."""
    return _VAULT_LABELS[cloud]


def _refuse(pointer: str, detail: str, *, reason: str = "credential_reference_invalid") -> NoReturn:
    raise InvalidSchemaError(
        "credential reference is invalid",
        errors=[ValidationIssue(pointer, detail)],
        reason=reason,
    )


def parse_key_vault_secret(
    uri: str, cloud: str, *, pointer: str = f"{POINTER}/secret_uri"
) -> KeyVaultSecretRef:
    """``uri`` as a secret on ``cloud``'s vault suffix, else ``invalid_schema`` (value-free)."""
    try:
        parts = urlsplit(uri)
        port = parts.port
    except ValueError:
        _refuse(pointer, "not a Key Vault secret identifier")
    if parts.scheme != "https" or not parts.hostname:
        _refuse(pointer, "a Key Vault secret identifier is an https URL")
    if parts.username is not None or parts.password is not None or port is not None:
        _refuse(pointer, "a Key Vault secret identifier carries no userinfo or port")
    if parts.query or parts.fragment:
        _refuse(pointer, "a Key Vault secret identifier carries no query or fragment")
    labels = tuple(parts.hostname.lower().split("."))
    tail = _VAULT_LABELS[cloud]
    if len(labels) != len(tail) + 1 or labels[1:] != tail or not labels[0]:
        _refuse(pointer, "the vault is not on the deployment cloud", reason="cross_cloud")
    segments = parts.path.split("/")
    if len(segments) not in (3, 4) or segments[0] != "" or segments[1] != "secrets":
        _refuse(pointer, "not a Key Vault secret identifier")
    version = segments[3] if len(segments) == 4 else None
    return KeyVaultSecretRef(host=parts.hostname.lower(), name=segments[2], version=version)


def _member(node: Mapping[str, Any], name: str, pointer: str) -> str:
    """The string member ``name``, bounded and free of known credential formats."""
    value = node.get(name)
    where = f"{pointer}/{name}"
    if not isinstance(value, str) or not value:
        _refuse(where, f"{name} must be a non-empty string")
    if len(value) > _MAX_LENGTH[name]:
        _refuse(where, f"{name} is too long")
    if _CREDENTIAL_FORMATS.search(value):
        _refuse(where, "a credential reference never holds a credential value")
    return value


def _parse_aws_secret(node: Mapping[str, Any], pointer: str) -> AwsSecretRef:
    value = _member(node, "secret_arn", pointer)
    match = _AWS_SECRET_ARN.fullmatch(value)
    if match is None:
        _refuse(f"{pointer}/secret_arn", "not an AWS Secrets Manager secret ARN")
    region = match["region"]
    if match["partition"] != "aws" or region.startswith(("cn-", "us-gov-")):
        _refuse(f"{pointer}/secret_arn", "only the commercial aws partition is accepted")
    return AwsSecretRef(
        partition="aws", region=region, account_id=match["account"], name=match["name"]
    )


def _parse_gcp_secret(node: Mapping[str, Any], pointer: str) -> GcpSecretVersionRef:
    value = _member(node, "secret_version_name", pointer)
    match = _GCP_SECRET_VERSION.fullmatch(value)
    if match is None:
        _refuse(f"{pointer}/secret_version_name", "not a Secret Manager secret version name")
    return GcpSecretVersionRef(
        project=match["project"], secret=match["secret"], version=match["version"]
    )


def _parse_kubernetes_secret(node: Mapping[str, Any], pointer: str) -> KubernetesSecretRef:
    name = _member(node, "kubernetes_secret_name", pointer)
    key = _member(node, "kubernetes_secret_key", pointer)
    if _K8S_NAME.fullmatch(name) is None:
        _refuse(f"{pointer}/kubernetes_secret_name", "not a DNS subdomain name")
    if _K8S_KEY.fullmatch(key) is None or key in (".", ".."):
        _refuse(f"{pointer}/kubernetes_secret_key", "not a Secret data key")
    return KubernetesSecretRef(name=name, key=key)


def _parse_vault_kv(node: Mapping[str, Any], pointer: str) -> VaultKvRef:
    mount = _member(node, "vault_mount", pointer)
    path = _member(node, "vault_path", pointer)
    key = _member(node, "vault_key", pointer)
    for name, value, grammar in (
        ("vault_mount", mount, _VAULT_MOUNT),
        ("vault_path", path, _VAULT_PATH),
        ("vault_key", key, _VAULT_KEY),
    ):
        if grammar.fullmatch(value) is None or _DOT_SEGMENT.search(value):
            _refuse(f"{pointer}/{name}", f"{name} is not a Vault KV path")
    return VaultKvRef(mount=mount, path=path, key=key)


def _parse_workload_identity(node: Mapping[str, Any], pointer: str) -> WorkloadIdentityRef:
    value = _member(node, "workload_identity_subject", pointer)
    where = f"{pointer}/workload_identity_subject"
    role = _IAM_ROLE_ARN.fullmatch(value)
    if role is not None:
        if role["partition"] != "aws":
            _refuse(where, "only the commercial aws partition is accepted")
        return WorkloadIdentityRef(subject=value, provider="aws_iam_role")
    if _GCP_SERVICE_ACCOUNT.fullmatch(value) is not None:
        return WorkloadIdentityRef(subject=value, provider="gcp_service_account")
    _refuse(where, "not an IAM role ARN or a Google service-account email")


def _as_mapping(ref: CredentialReference | Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(ref, CredentialReference):
        return ref.model_dump(mode="json", exclude_none=True)
    return ref


def parse_credential_reference(
    ref: CredentialReference | Mapping[str, Any],
    *,
    cloud: str | None,
    pointer: str = POINTER,
) -> ParsedReference:
    """``ref`` parsed into its parts, else ``invalid_schema`` (value-free).

    Checks the exact members of the kind, the identifier grammar of each member and, for a
    Government ``cloud``, that the kind is an Azure kind (``credential_kind_not_enabled``).
    ``cloud`` ``None`` skips only the cloud checks. Does not apply ``accepted_kinds``: use
    :func:`check_credential_reference` on a write path.
    """
    node = _as_mapping(ref)
    kind = node.get("kind")
    if not isinstance(kind, str) or kind not in ALL_KINDS:
        _refuse(f"{pointer}/kind", "unknown credential kind")
    if cloud == "government" and kind not in AZURE_KINDS:
        _refuse(
            pointer, "Government accepts the Azure credential kinds only", reason=KIND_NOT_ENABLED
        )
    own = set(CREDENTIAL_KIND_MEMBERS[kind])
    present = {k for k, v in node.items() if k != "kind" and v is not None}
    # A managed identity without a client id is the system-assigned one.
    if present != own and not (kind == "managed_identity" and not present):
        _refuse(pointer, f"{kind} needs {', '.join(sorted(own))} and nothing else")
    if kind == "key_vault_secret":
        if cloud is None:
            _refuse(pointer, "a Key Vault reference needs the deployment cloud")
        return parse_key_vault_secret(
            str(node["secret_uri"]), cloud, pointer=f"{pointer}/secret_uri"
        )
    if kind == "managed_identity":
        client_id = node.get("managed_identity_client_id")
        return ManagedIdentityRef(client_id=None if client_id is None else str(client_id))
    if kind == "aws_secrets_manager":
        return _parse_aws_secret(node, pointer)
    if kind == "gcp_secret_manager":
        return _parse_gcp_secret(node, pointer)
    if kind == "kubernetes_secret":
        return _parse_kubernetes_secret(node, pointer)
    if kind == "vault_kv":
        return _parse_vault_kv(node, pointer)
    return _parse_workload_identity(node, pointer)


def check_credential_reference(
    reference: CredentialReference | Mapping[str, Any],
    cloud: CloudName,
    *,
    accepted_kinds: frozenset[str] = AZURE_KINDS,
) -> CredentialReference:
    """``reference`` validated for ``cloud``: an accepted kind with its members and nothing else.

    ``key_vault_secret`` needs ``secret_uri`` on the cloud's vault suffix; ``managed_identity``
    takes an optional ``managed_identity_client_id``; the PRP-86 kinds need exactly their
    members (see
    :func:`parse_credential_reference`). A kind outside ``accepted_kinds`` (default the two
    Azure kinds) is refused with reason ``credential_kind_not_enabled`` before its members are
    read. Returns the parsed model.
    """
    if isinstance(reference, CredentialReference):
        model = reference
    else:
        try:
            model = CredentialReference.model_validate(reference)
        except ValidationError as exc:
            raise InvalidSchemaError(
                "credential reference is invalid",
                errors=[
                    ValidationIssue(POINTER + "".join(f"/{p}" for p in err["loc"]), err["type"])
                    for err in exc.errors(include_input=False, include_url=False)
                ],
                reason="credential_reference_invalid",
            ) from None
    if model.kind not in accepted_kinds:
        _refuse(POINTER, "this credential kind is not enabled here", reason=KIND_NOT_ENABLED)
    if model.kind == "key_vault_secret":
        if model.secret_uri is None or _extra_members(model, "secret_uri"):
            _refuse(POINTER, "key_vault_secret needs secret_uri and nothing else")
        parse_key_vault_secret(model.secret_uri, cloud)
    elif model.kind == "managed_identity":
        if _extra_members(model, "managed_identity_client_id"):
            _refuse(POINTER, "managed_identity takes managed_identity_client_id only")
    else:
        parse_credential_reference(model, cloud=cloud)
    return model


def _extra_members(model: CredentialReference, own: str) -> bool:
    dumped = model.model_dump(exclude_none=True)
    return bool(set(dumped) - {"kind", own})
