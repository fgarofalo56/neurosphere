"""No static credential in the configuration of a portable adapter outside ``NS_ENV=local``.

The twin of ``_refuse_secrets_outside_local`` in ``neurosphere_core.clients.factories`` (which
stays the Azure rule). Every factory of this package runs :func:`check_environment` first, and a
composition outside local cannot start a store, a broker or a bucket without one of them.
Refusals name the variable, never its value.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

from neurosphere_core.cloud.settings import Settings

from neurosphere_adapters_cloudauth.errors import STATIC_CREDENTIAL, config_error

__all__ = ["check_environment", "looks_like_a_credential", "refuse_static_credentials"]

#: The settings of the portable adapters, longest prefix first.
_PREFIXES: Final = (
    "NS_WORKLOAD_IDENTITY",
    "NS_OBJECTSTORE_",
    "NS_POSTGRES_",
    "NS_SECRETS_",
    "NS_GOOGLE_",
    "NS_KAFKA_",
    "NS_VAULT_",
    "NS_AWS_",
    "NS_GCS_",
    "NS_S3_",
)
_WORDS: Final = re.compile(
    r"(PASSWORD|PASSWD|SECRET|TOKEN|KEY|CREDENTIAL|HMAC|CONNECTION_STRING|DSN)"
)
#: Names with one of those words that hold an identifier or a reference, never a value.
_IDENTIFIERS: Final = frozenset({"NS_SECRETS_KEY_WRAP_KEY"})
_VALUES: Final = re.compile(
    "|".join(
        (
            r"-----BEGIN ",
            r"eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.",
            r"(AKIA|ASIA)[A-Z0-9]{16}",
            r"\bhv[sbr]\.[A-Za-z0-9_-]{20,}",
            r"\bya29\.",
            r"(AccountKey|SharedAccessKey|password|pwd)\s*=\s*[^\s;]",
            r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/@:]*:[^\s/@]+@",
        )
    ),
    re.IGNORECASE,
)


def looks_like_a_credential(value: str) -> bool:
    return _VALUES.search(value) is not None


def refuse_static_credentials(settings: Settings, **values: str | None) -> None:
    """Refuse any given value unless ``NS_ENV=local``; keyword names are the setting names."""
    if settings.env == "local":
        return
    for name, value in values.items():
        if value:
            raise config_error(STATIC_CREDENTIAL, name, "is allowed only when NS_ENV is local")


def _is_secret_name(name: str, prefix: str) -> bool:
    if name in _IDENTIFIERS or name.endswith("_REFERENCE"):
        return False
    return _WORDS.search(name[len(prefix) :]) is not None


def check_environment(settings: Settings, environ: Mapping[str, str]) -> None:
    """Refuse a password, key, connection string or access key in a portable ``NS_*`` setting."""
    if settings.env == "local":
        return
    for raw, value in sorted(environ.items()):
        name = raw.upper()  # pydantic settings match names without regard to case
        prefix = next((p for p in _PREFIXES if name.startswith(p)), None)
        if prefix is None or not value:
            continue
        if _is_secret_name(name, prefix):
            raise config_error(STATIC_CREDENTIAL, name, "is allowed only when NS_ENV is local")
        if looks_like_a_credential(value):
            raise config_error(STATIC_CREDENTIAL, name, "must not hold a credential value")
