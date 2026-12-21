"""``NS_TICKETS_*`` settings and the host rules (PRP-133 items 3 and 7; in core so the API can
read them without importing the connector package).

No value here is secret: the credential is a Key Vault secret REFERENCE (``CREDENTIAL_URI``),
resolved by the executor worker's managed identity at call time; the token itself never appears
in a setting, an intent, an audit record or a log line.

Hosts (docs/connectors/verification/github-issues.md, G11 and G12):

* ``api.github.com`` (default): GitHub.com, base ``https://api.github.com``;
* ``api.<subdomain>.ghe.com``: GHE.com data residency, base ``https://api.<subdomain>.ghe.com``;
* any other bare hostname only with ``NS_TICKETS_GITHUB_ENTERPRISE_SERVER=true``: GitHub
  Enterprise Server, base ``https://<host>/api/v3``.

Every host is a Commercial target: a Government deployment refuses the configuration
(``ticket_host_outside_cloud``) and never reroutes. Hostnames are matched as whole DNS labels,
never as substrings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from neurosphere_contracts.connectors.v1.connector_manifest import CredentialRef
from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = [
    "CREDENTIAL_NAME",
    "GITHUB_API_HOST",
    "TICKETS_CONSOLE_URL_INVALID",
    "TICKETS_CREDENTIAL_UNCONFIGURED",
    "TICKETS_DISABLED",
    "TICKETS_HOST_INVALID",
    "TICKETS_HOST_OUTSIDE_CLOUD",
    "TICKETS_REPOSITORY_UNCONFIGURED",
    "TICKETS_SETTINGS_INVALID",
    "GitHubTarget",
    "TicketsGithubSettings",
    "console_base",
    "load_tickets_settings",
    "resolve_target",
]

GITHUB_API_HOST: Final = "api.github.com"
CREDENTIAL_NAME: Final = "github_token"

TICKETS_DISABLED: Final = "tickets_github_disabled"
TICKETS_SETTINGS_INVALID: Final = "tickets_github_settings_invalid"
TICKETS_REPOSITORY_UNCONFIGURED: Final = "tickets_github_repository_unconfigured"
TICKETS_CREDENTIAL_UNCONFIGURED: Final = "tickets_github_credential_unconfigured"
TICKETS_HOST_INVALID: Final = "ticket_host_invalid"
TICKETS_HOST_OUTSIDE_CLOUD: Final = "ticket_host_outside_cloud"
TICKETS_CONSOLE_URL_INVALID: Final = "tickets_console_url_invalid"

_REPOSITORY: Final = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_LABEL: Final = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOSTNAME: Final = re.compile(rf"^{_LABEL}(?:\.{_LABEL})+$")
_GHE_COM: Final = re.compile(rf"^api\.{_LABEL}\.ghe\.com$")
_CONSOLE: Final = re.compile(rf"^https://{_LABEL}(?:\.{_LABEL})*(?::[0-9]{{1,5}})?$")
#: The Key Vault host of each cloud: a commercial deployment reads only vault.azure.net.
_VAULT_SUFFIX: Final = {"commercial": ".vault.azure.net", "government": ".vault.usgovcloudapi.net"}


class TicketsGithubSettings(BaseSettings):
    """``NS_TICKETS_GITHUB_*``: off by default."""

    model_config = SettingsConfigDict(env_prefix="NS_TICKETS_GITHUB_", frozen=True, extra="ignore")

    enabled: bool = False
    #: ``owner/name`` of the ONE repository tickets are written to.
    repository: str | None = None
    #: API host only (no scheme, no path).
    host: str = GITHUB_API_HOST
    #: ``true`` when ``host`` is a GitHub Enterprise Server instance (base ``/api/v3``).
    enterprise_server: bool = False
    #: Key Vault secret identifier holding the GitHub App or fine-grained token (a reference).
    credential_uri: str | None = None


class _ConsoleSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NS_TICKETS_", frozen=True, extra="ignore")

    #: Origin of the NeuroSphere console for the deep link (``https://host[:port]``).
    console_url: str | None = None


def load_tickets_settings() -> TicketsGithubSettings:
    """``NS_TICKETS_GITHUB_*``; a malformed value raises ``ValueError`` (no value echoed)."""
    try:
        return TicketsGithubSettings()
    except ValidationError:
        raise ValueError(TICKETS_SETTINGS_INVALID) from None


def console_base() -> str:
    """The deep-link origin, or ``""`` (links are then console paths). Invalid: ``ValueError``."""
    try:
        value = _ConsoleSettings().console_url
    except ValidationError:
        raise ValueError(TICKETS_CONSOLE_URL_INVALID) from None
    if not value:
        return ""
    origin = value.rstrip("/")
    if not _CONSOLE.fullmatch(origin):
        raise ValueError(TICKETS_CONSOLE_URL_INVALID)
    return origin


@dataclass(frozen=True, slots=True)
class GitHubTarget:
    """The configured repository and host; nothing here comes from a request."""

    host: str
    base_url: str
    repository: str
    credential: CredentialRef


def resolve_target(settings: TicketsGithubSettings, *, cloud: str) -> GitHubTarget | str:
    """The target, or the reason code it cannot be registered (never the setting value)."""
    if not settings.enabled:
        return TICKETS_DISABLED
    if cloud != "commercial":
        return TICKETS_HOST_OUTSIDE_CLOUD
    repository = (settings.repository or "").strip()
    if not _REPOSITORY.fullmatch(repository):
        return TICKETS_REPOSITORY_UNCONFIGURED
    host = settings.host.strip().lower()
    if not _HOSTNAME.fullmatch(host):
        return TICKETS_HOST_INVALID
    if host == GITHUB_API_HOST or _GHE_COM.fullmatch(host):
        if settings.enterprise_server:
            return TICKETS_HOST_INVALID
        base = f"https://{host}"
    elif settings.enterprise_server and not (
        host == "github.com" or host.endswith(".github.com") or host.endswith(".ghe.com")
    ):
        base = f"https://{host}/api/v3"
    else:
        return TICKETS_HOST_INVALID
    uri = (settings.credential_uri or "").strip()
    try:
        credential = CredentialRef(name=CREDENTIAL_NAME, vault_ref=uri)
    except ValidationError:
        return TICKETS_CREDENTIAL_UNCONFIGURED
    vault_host = uri.split("/", 3)[2]
    if not vault_host.endswith(_VAULT_SUFFIX[cloud]):
        return TICKETS_CREDENTIAL_UNCONFIGURED
    return GitHubTarget(host=host, base_url=base, repository=repository, credential=credential)
