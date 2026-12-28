"""``CloudAuthSettings``: ``NS_WORKLOAD_IDENTITY*`` and ``NS_SECRETS_*``, validated once.

Every value is an identifier, an address or an allowlist. An unset allowlist allows nothing. A
violation is ``PortUnavailableError`` (``cloudauth_config``) naming the variable and the rule,
never the value. ``docs/runbooks/workload-identity.md`` lists the settings per platform.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Final, Literal
from urllib.parse import urlsplit

from neurosphere_contracts.admin.v1.credential_reference import CredentialReference
from neurosphere_core.cloud.settings import Settings
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.platform._names import DeploymentTarget
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.secret_refs import reference_from_text

from neurosphere_adapters_cloudauth.errors import SETTINGS_INVALID, config_error
from neurosphere_adapters_cloudauth.guard import check_environment
from neurosphere_adapters_cloudauth.regions import AWS_REGIONS

__all__ = [
    "EKS_AUDIENCE",
    "EKS_TOKEN_FILE",
    "KAFKA_TOKEN_FILE",
    "VAULT_TOKEN_FILE",
    "CloudAuthSettings",
    "Identity",
    "VaultSettings",
    "load_cloudauth_settings",
]

Identity = Literal["azure", "eks", "gke", "kubernetes", "none"]

#: Where the kubelet puts the projected token of each audience. Fixed: a path from a setting could
#: point at another identity's token. The EKS path is the one its webhook mounts
#: (https://docs.aws.amazon.com/eks/latest/userguide/pod-configuration.html, read 2026-12-28).
EKS_TOKEN_FILE: Final = "/var/run/secrets/eks.amazonaws.com/serviceaccount/token"  # noqa: S105 - a path
VAULT_TOKEN_FILE: Final = "/var/run/secrets/neurosphere/vault/token"  # noqa: S105 - a path
KAFKA_TOKEN_FILE: Final = "/var/run/secrets/neurosphere/kafka/token"  # noqa: S105 - a path
EKS_AUDIENCE: Final = "sts.amazonaws.com"

_IDENTITIES: Final[Mapping[DeploymentTarget, frozenset[str]]] = {
    DeploymentTarget.AZURE: frozenset({"azure", "none"}),
    DeploymentTarget.AWS: frozenset({"eks", "none"}),
    DeploymentTarget.GCP: frozenset({"gke", "none"}),
    DeploymentTarget.KUBERNETES: frozenset({"kubernetes", "none"}),
}
_ACCOUNT: Final = re.compile(r"[0-9]{12}")
_PROJECT: Final = re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]")
_ROLE_ARN: Final = re.compile(
    r"arn:aws:iam::[0-9]{12}:role/([A-Za-z0-9+=,.@_-]{1,512}/)*[A-Za-z0-9_+=,.@-]{1,64}"
)
_SERVICE_ACCOUNT: Final = re.compile(
    r"[a-z][a-z0-9-]{4,28}[a-z0-9]@[a-z][a-z0-9-]{4,28}[a-z0-9]\.iam\.gserviceaccount\.com"
)
_SUBJECTS: Final[Mapping[str, re.Pattern[str]]] = {"eks": _ROLE_ARN, "gke": _SERVICE_ACCOUNT}
_VAULT_PATH: Final = re.compile(r"[A-Za-z0-9._-]{1,64}(/[A-Za-z0-9._-]{1,64}){0,15}")
_VAULT_NAME: Final = re.compile(r"[A-Za-z0-9._-]{1,64}")
_HOST: Final = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
_DOTS: Final = re.compile(r"(^|/)\.{1,2}(/|$)")
#: Directories that hold the pod's own identity tokens: never a secret mount, nor above one.
_IDENTITY_DIRS: Final = (
    "/run/secrets/kubernetes.io",
    "/run/secrets/eks.amazonaws.com",
    "/run/secrets/neurosphere/vault",
    "/run/secrets/neurosphere/kafka",
)
_SYSTEM_DIRS: Final = ("/proc", "/sys", "/dev")


@dataclass(frozen=True, slots=True)
class VaultSettings:
    """One Vault or OpenBao server. ``address`` is the exact origin every call goes to."""

    address: str
    mount: str
    path_prefix: str
    role: str
    audience: str


@dataclass(frozen=True, slots=True)
class CloudAuthSettings:
    platform: DeploymentTarget
    env: str
    identity: Identity = "none"
    #: The IAM role ARN (``eks``) or Google service-account email (``gke``) of this deployment.
    subject: str | None = None
    #: The exact issuer of the cluster's service-account tokens.
    issuer: str | None = None
    aws_accounts: frozenset[str] = frozenset()
    aws_region: str | None = None
    gcp_projects: frozenset[str] = frozenset()
    k8s_mount_roots: tuple[str, ...] = ()
    vault: VaultSettings | None = None
    #: KMS key ARN, Cloud KMS key name or ``<transit mount>/<key>``.
    key_wrap_key: str | None = None
    postgres_reference: CredentialReference | None = None
    model_reference: CredentialReference | None = None
    databricks_reference: CredentialReference | None = None
    #: Access key id and secret key of an S3-compatible store that has no cloud identity.
    s3_references: tuple[CredentialReference, CredentialReference] | None = None


class _Values:
    def __init__(self, environ: Mapping[str, str]) -> None:
        # The services' pydantic settings match names without regard to case.
        self._values = {k.upper(): v.strip() for k, v in environ.items() if v.strip()}

    def get(self, name: str) -> str | None:
        return self._values.get(name)

    def matching(self, name: str, pattern: re.Pattern[str], rule: str) -> str | None:
        value = self.get(name)
        if value is not None and (pattern.fullmatch(value) is None or _DOTS.search(value)):
            raise _refuse(name, rule)
        return value

    def listed(self, name: str, pattern: re.Pattern[str], rule: str) -> frozenset[str]:
        items = [part.strip() for part in (self.get(name) or "").split(",") if part.strip()]
        if any(pattern.fullmatch(item) is None for item in items):
            raise _refuse(name, rule)
        return frozenset(items)


def _refuse(variable: str, rule: str) -> PortUnavailableError:
    return config_error(SETTINGS_INVALID, variable, rule)


def _origin(variable: str, value: str, *, local: bool) -> str:
    """``value`` as a bare origin, normalised; every request URL is built from it."""
    rule = "must be an https origin with a host and no user, path, query or fragment"
    if not value.isascii() or not value.isprintable() or "\\" in value or " " in value:
        raise _refuse(variable, rule)
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise _refuse(variable, rule) from None
    host = (parts.hostname or "").lower()
    if (
        "@" in parts.netloc
        or "?" in value
        or "#" in value
        or parts.path not in ("", "/")
        or _HOST.fullmatch(host) is None
        or parts.scheme not in ("https", "http")
    ):
        raise _refuse(variable, rule)
    if parts.scheme == "http" and not local:
        raise _refuse(variable, "must use https when NS_ENV is not local")
    return f"{parts.scheme}://{host}" + ("" if port is None else f":{port}")


def _issuer(values: _Values) -> str | None:
    name = "NS_WORKLOAD_IDENTITY_ISSUER"
    value = values.get(name)
    if value is None:
        return None
    try:
        parts = urlsplit(value)
        usable = parts.scheme == "https" and bool(parts.hostname) and "@" not in parts.netloc
    except ValueError:
        usable = False
    if not usable or not value.isascii() or "?" in value or "#" in value:
        raise _refuse(name, "must be the https issuer URL of the cluster")
    return value  # compared exactly, so it is not normalised


def _inside(path: PurePosixPath, parent: PurePosixPath) -> bool:
    return path == parent or parent in path.parents


def _mount_roots(values: _Values) -> tuple[str, ...]:
    name = "NS_SECRETS_K8S_MOUNT_ROOTS"
    roots = [part.strip() for part in (values.get(name) or "").split(",") if part.strip()]
    for root in roots:
        path = PurePosixPath(root)
        if not path.is_absolute() or ".." in path.parts or "\\" in root or len(path.parts) < 3:
            raise _refuse(name, "must list absolute directories at least two levels deep")
        # /var/run is a link to /run on the usual images.
        plain = PurePosixPath(root.replace("/var/run/", "/run/", 1))
        if any(_inside(plain, PurePosixPath(d)) for d in _SYSTEM_DIRS):
            raise _refuse(name, "must not name a system directory")
        for identity in map(PurePosixPath, _IDENTITY_DIRS):
            if _inside(plain, identity) or _inside(identity, plain):
                raise _refuse(name, "must not contain or lie under a workload identity token")
    return tuple(roots)


def _vault(values: _Values, *, local: bool) -> VaultSettings | None:
    address = values.get("NS_SECRETS_VAULT_ADDRESS")
    if address is None:
        return None
    if (values.get("NS_SECRETS_VAULT_AUTH") or "kubernetes") != "kubernetes":
        raise _refuse("NS_SECRETS_VAULT_AUTH", "must be kubernetes")
    role = values.matching("NS_SECRETS_VAULT_ROLE", _VAULT_NAME, "must be a role name")
    prefix = values.matching("NS_SECRETS_VAULT_PATH_PREFIX", _VAULT_PATH, "must be a KV path")
    if role is None:
        raise _refuse("NS_SECRETS_VAULT_ROLE", "is required with NS_SECRETS_VAULT_ADDRESS")
    if prefix is None:
        raise _refuse("NS_SECRETS_VAULT_PATH_PREFIX", "is required with NS_SECRETS_VAULT_ADDRESS")
    mount = values.matching("NS_SECRETS_VAULT_MOUNT", _VAULT_PATH, "must be a mount path")
    audience = values.matching("NS_SECRETS_VAULT_AUDIENCE", _VAULT_NAME, "must be an audience")
    return VaultSettings(
        address=_origin("NS_SECRETS_VAULT_ADDRESS", address, local=local),
        mount=mount or "secret",
        path_prefix=prefix,
        role=role,
        audience=audience or "vault",
    )


def _reference(
    values: _Values, name: str, platform: DeploymentTarget
) -> CredentialReference | None:
    text = values.get(name)
    if text is None:
        return None
    try:
        return reference_from_text(text, platform=platform)
    except InvalidSchemaError:
        pass
    raise _refuse(name, "must be a secret reference this platform can read")


def load_cloudauth_settings(settings: Settings, environ: Mapping[str, str]) -> CloudAuthSettings:
    """Validate ``environ`` for the deployment. Static credentials are refused first."""
    check_environment(settings, environ)
    values, platform = _Values(environ), settings.platform
    identity = values.get("NS_WORKLOAD_IDENTITY") or "none"
    if identity not in _IDENTITIES[platform]:
        allowed = ", ".join(sorted(_IDENTITIES[platform]))
        raise _refuse("NS_WORKLOAD_IDENTITY", f"must be one of {allowed} on {platform.value}")
    subject = values.get("NS_WORKLOAD_IDENTITY_SUBJECT")
    grammar = _SUBJECTS.get(identity)
    if grammar is not None and (subject is None or grammar.fullmatch(subject) is None):
        rule = "must be an IAM role ARN" if identity == "eks" else "must be a service-account email"
        raise _refuse("NS_WORKLOAD_IDENTITY_SUBJECT", rule)
    region = values.get("NS_SECRETS_AWS_REGION")
    if region is not None and region not in AWS_REGIONS:
        raise _refuse("NS_SECRETS_AWS_REGION", "must be a commercial AWS region")
    if identity == "eks" and region is None:
        raise _refuse("NS_SECRETS_AWS_REGION", "is required with NS_WORKLOAD_IDENTITY=eks")
    issuer = _issuer(values)
    vault = _vault(values, local=settings.env == "local")
    if issuer is None and (vault is not None or identity in ("eks", "kubernetes")):
        raise _refuse(
            "NS_WORKLOAD_IDENTITY_ISSUER", "is required where a service-account token is used"
        )
    s3_id = _reference(values, "NS_SECRETS_S3_KEY_ID_REFERENCE", platform)
    s3_key = _reference(values, "NS_SECRETS_S3_SECRET_KEY_REFERENCE", platform)
    if (s3_id is None) != (s3_key is None):
        raise _refuse(
            "NS_SECRETS_S3_KEY_ID_REFERENCE", "and NS_SECRETS_S3_SECRET_KEY_REFERENCE go together"
        )
    return CloudAuthSettings(
        s3_references=None if s3_id is None or s3_key is None else (s3_id, s3_key),
        platform=platform,
        env=settings.env,
        identity=identity,  # pyright: ignore[reportArgumentType]  # one of _IDENTITIES
        subject=subject if grammar is not None else None,
        issuer=issuer,
        aws_accounts=values.listed("NS_SECRETS_AWS_ACCOUNTS", _ACCOUNT, "must list account ids"),
        aws_region=region,
        gcp_projects=values.listed("NS_SECRETS_GCP_PROJECTS", _PROJECT, "must list project ids"),
        k8s_mount_roots=_mount_roots(values),
        vault=vault,
        key_wrap_key=values.get("NS_SECRETS_KEY_WRAP_KEY"),
        postgres_reference=_reference(values, "NS_SECRETS_POSTGRES_PASSWORD_REFERENCE", platform),
        model_reference=_reference(values, "NS_SECRETS_MODEL_TOKEN_REFERENCE", platform),
        databricks_reference=_reference(values, "NS_SECRETS_DATABRICKS_TOKEN_REFERENCE", platform),
    )
