"""``ConnectorDescriptor``: how an estate connector registers itself (PRP-117, clarification 1).

A package exposes one descriptor through the entry point group ``neurosphere.connectors`` (entry
name equals ``kind``). The runner, the settings validator and the conformance suite all read it.
Everything is validated at construction so a bad descriptor fails at import, not at run time.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

from neurosphere_contracts.connectors.v1.connector_manifest import Granularity

from neurosphere_connector.estate import NotBuiltConnector
from neurosphere_connector.manifest import build_manifest

if TYPE_CHECKING:
    from neurosphere_connector.estate import EstateConnector, RunContext
    from neurosphere_connector.write import WriteConnector

__all__ = [
    "MAX_INTERVAL_SECONDS",
    "RESERVED_SETTING_KEYS",
    "ConnectorDescriptor",
    "SettingSpec",
    "not_built_descriptor",
]

Cloud = Literal["commercial", "government"]
CredentialKind = Literal["key_vault_secret", "managed_identity"]

#: Settings the runner itself reads (clarification 14); a connector may not declare them.
RESERVED_SETTING_KEYS = frozenset(
    {"pseudonym_salt_uri", "producer_vault_uri", "interval_seconds", "producer_id", "source_id"}
)

#: Longest ``interval_seconds`` the runner schedules. Here, not in the worker, so the API-side
#: validator needs no runner import.
MAX_INTERVAL_SECONDS = 7 * 86400

_KIND = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# Same pattern as the schema's propertyNames "not" rule (connector-config.schema.json).
_REFUSED_KEY = re.compile(r"(secret|passw|pwd|token|key|sas|signature|credential|connection)")
_CONTENT_TOKENS = frozenset(
    {
        "prompt",
        "prompts",
        "completion",
        "completions",
        "message",
        "messages",
        "body",
        "content",
        "contents",
        "text",
        "response",
        "transcript",
    }
)
_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_VERIFICATION = re.compile(r"^docs/connectors/verification/[a-z0-9][a-z0-9-]*\.md$")
_PACKAGE_DIR = re.compile(r"^[a-z][a-z0-9-]{1,62}$")


def _is_bare_host(host: str) -> bool:
    if not host or len(host) > 253 or host != host.lower():
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return False
    labels = host.split(".")
    if len(labels) < 2 or not all(_LABEL.fullmatch(label) for label in labels):
        return False
    return not labels[-1].isdigit()


_SCOPE_SUFFIX = "/.default"


#: An Entra resource named by its lowercase application id (PRP-121: the Azure Databricks
#: resource has no documented URI form, only ``<application id>/.default``).
_APP_ID_SCOPE = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/\.default"
)


def _is_token_scope(scope: str) -> bool:
    if _APP_ID_SCOPE.fullmatch(scope):
        return True
    if not scope.startswith("https://") or not scope.endswith(_SCOPE_SUFFIX):
        return False
    host = scope[len("https://") : -len(_SCOPE_SUFFIX)]
    return "*" not in scope and _is_bare_host(host)


@dataclass(frozen=True)
class SettingSpec:
    """One bounded scalar setting a connector accepts in ``ConnectorConfig.settings``."""

    key: str
    type: Literal["string", "integer", "boolean"]
    required: bool = False
    description: str = ""
    max_length: int = 512
    min_value: int | None = None
    max_value: int | None = None

    def __post_init__(self) -> None:
        if not _KEY.fullmatch(self.key):
            raise ValueError("setting key must match ^[a-z][a-z0-9_]{0,63}$")
        if _REFUSED_KEY.search(self.key):
            raise ValueError("setting key looks like a secret name (refused by the contract)")
        if self.key in RESERVED_SETTING_KEYS:
            raise ValueError("setting key is reserved for the runner")
        if _CONTENT_TOKENS & set(self.key.split("_")):
            raise ValueError("setting key is named like a content or body field")
        if self.type not in ("string", "integer", "boolean"):
            raise ValueError("setting type must be string, integer or boolean")
        if not 1 <= self.max_length <= 512:
            raise ValueError("max_length must be 1..512")
        if (
            self.min_value is not None
            and self.max_value is not None
            and self.min_value > self.max_value
        ):
            raise ValueError("min_value exceeds max_value")
        if self.type != "integer" and (self.min_value is not None or self.max_value is not None):
            raise ValueError("min_value and max_value apply to integer settings only")


@dataclass(frozen=True, eq=False)
class ConnectorDescriptor:
    """Static description of an estate connector package.

    ``credential_kinds`` lists the ``CredentialReference.kind`` values the connector accepts
    (``key_vault_secret``, ``managed_identity``); an empty tuple means it takes no credential.
    ``build(ctx)`` returns the connector for a scheduled run. Only read connectors are scheduled,
    so it is required for ``mode="read"`` and may be None for ``mode="write"``.
    ``conformance_factory()`` builds the connector from fakes only (no network) for the contract
    kit; a built write connector returns its ``WriteConnector``.
    """

    kind: str
    display_name: str
    mode: Literal["read", "write"]
    status: Literal["built", "not_built"]
    not_built_reason: str | None
    verification_file: str
    supported_clouds: tuple[Cloud, ...]
    allowed_hosts: tuple[str, ...]
    settings: Mapping[str, SettingSpec]
    default_interval_seconds: int
    min_interval_seconds: int
    emits_events: bool
    credential_kinds: tuple[CredentialKind, ...]
    build: Callable[[RunContext], EstateConnector] | None
    conformance_factory: Callable[[], EstateConnector | WriteConnector]
    #: Managed-identity token scopes the connector may ask ``RunContext.tokens`` for
    #: (clarification 19): each ``https://<bare host>/.default``, no wildcard, unique.
    token_scopes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not _KIND.fullmatch(self.kind):
            raise ValueError("kind must be a lowercase token")
        if not self.display_name.strip() or len(self.display_name) > 80:
            raise ValueError("display_name must be 1..80 characters")
        if self.mode not in ("read", "write"):
            raise ValueError("mode must be read or write")
        if self.mode == "read" and self.build is None:
            raise ValueError("a read connector needs a build callable")
        if self.status not in ("built", "not_built"):
            raise ValueError("status must be built or not_built")
        if (self.status == "not_built") != bool(self.not_built_reason):
            raise ValueError("not_built_reason is required if and only if status is not_built")
        if self.not_built_reason is not None and len(self.not_built_reason) > 200:
            raise ValueError("not_built_reason must be at most 200 characters")
        if not _VERIFICATION.fullmatch(self.verification_file):
            raise ValueError("verification_file must be docs/connectors/verification/<name>.md")
        if not self.supported_clouds or not set(self.supported_clouds) <= {
            "commercial",
            "government",
        }:
            raise ValueError(
                "supported_clouds must be a non-empty subset of commercial, government"
            )
        if len(set(self.supported_clouds)) != len(self.supported_clouds):
            raise ValueError("supported_clouds must be unique")
        if not all(_is_bare_host(h) for h in self.allowed_hosts):
            raise ValueError("allowed_hosts must be bare lowercase hostnames")
        if not set(self.credential_kinds) <= {"key_vault_secret", "managed_identity"}:
            raise ValueError("credential_kinds must be key_vault_secret or managed_identity")
        if self.min_interval_seconds < 1:
            raise ValueError("min_interval_seconds must be at least 1")
        if self.min_interval_seconds > self.default_interval_seconds:
            raise ValueError("min_interval_seconds exceeds default_interval_seconds")
        if len(set(self.token_scopes)) != len(self.token_scopes):
            raise ValueError("token_scopes must be unique")
        if len(self.token_scopes) > 8 or not all(_is_token_scope(s) for s in self.token_scopes):
            raise ValueError(
                "token_scopes must be at most 8 of https://<bare host>/.default or "
                "<application id>/.default"
            )
        if len(self.settings) > 32:
            raise ValueError("at most 32 settings")
        for key, spec in self.settings.items():
            if key != spec.key:
                raise ValueError("settings map key must equal the SettingSpec key")
        object.__setattr__(self, "settings", MappingProxyType(dict(self.settings)))


def not_built_descriptor(
    *,
    kind: str,
    display_name: str,
    package_dir: str,
    owner_prp: str,
    mode: Literal["read", "write"] = "read",
    supported_clouds: Sequence[Cloud] = ("commercial",),
) -> ConnectorDescriptor:
    """Scaffold descriptor for a connector that is planned but not built.

    The manifest claims only ``health_reporting``: no read capability, no write action.
    """
    if not _PACKAGE_DIR.fullmatch(package_dir):
        raise ValueError("package_dir must be the lowercase, dash-separated directory name")
    reason = f"Not built yet: scheduled in {owner_prp}."
    manifest = build_manifest(
        name=package_dir,
        version="0.0.0",
        capabilities=["health_reporting"],
        supported_clouds=list(supported_clouds),
        granularity=Granularity(time_grain="unknown", subject_level="unknown"),
    )

    def make(*_ctx: object) -> EstateConnector:
        return NotBuiltConnector(manifest)

    return ConnectorDescriptor(
        kind=kind,
        display_name=display_name,
        mode=mode,
        status="not_built",
        not_built_reason=reason,
        verification_file=f"docs/connectors/verification/{package_dir}.md",
        supported_clouds=tuple(supported_clouds),
        allowed_hosts=(),
        settings={},
        default_interval_seconds=3600,
        min_interval_seconds=300,
        emits_events=False,
        credential_kinds=("key_vault_secret", "managed_identity"),
        build=make,
        conformance_factory=make,
    )
