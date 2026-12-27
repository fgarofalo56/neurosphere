"""``ObjectStoreSettings``: the ``NS_OBJECTSTORE_*`` environment and the two bucket names.

Read from the mapping the caller passes (``BackendContext.environ``). Outside ``NS_ENV=local``
plain HTTP, emulator endpoints and static access keys are refused. Errors name the variable and
the rule, never the value.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

from neurosphere_core.platform.errors import PortUnavailableError

__all__ = [
    "LOCAL_GCS_ENDPOINT",
    "LOCAL_S3_ENDPOINT",
    "PURPOSES",
    "ObjectStoreSettings",
    "bucket_name",
    "load_objectstore_settings",
]

#: The compose fragments under ``infra/compose/portable``.
LOCAL_S3_ENDPOINT: Final = "http://127.0.0.1:29000"
LOCAL_GCS_ENDPOINT: Final = "http://127.0.0.1:29443"

# The workers' ``OBJECT_PURPOSES`` and container settings, repeated because this package must not
# import a service; a test compares them.
PURPOSES: Final = ("archive", "quarantine", "replay", "lifecycle_archive")
_ARCHIVE: Final = ("NS_ARCHIVE_CONTAINER", "ns-archive")
_QUARANTINE: Final = ("NS_QUARANTINE_CONTAINER", "ns-quarantine")

_CONFIG: Final = "objectstore_config"
_STATIC: Final = "objectstore_static_credential"
_KEY_PREFIXES: Final = ("NS_OBJECTSTORE_", "NS_S3_", "NS_GCS_", "NS_AWS_", "NS_GOOGLE_")
_KEY_WORDS: Final = ("KEY", "SECRET", "TOKEN", "CREDENTIAL", "PASSWORD", "HMAC")
_BOOLEANS: Final = {"true": True, "1": True, "false": False, "0": False}


@dataclass(frozen=True, slots=True)
class ObjectStoreSettings:
    s3_endpoint_url: str | None = None
    s3_region: str | None = None
    s3_force_path_style: bool = False
    gcs_project: str | None = None
    gcs_api_endpoint: str | None = None


def _upper(environ: Mapping[str, str]) -> dict[str, str]:
    # The services' pydantic settings match names without regard to case.
    return {key.upper(): value for key, value in environ.items()}


def _refuse(reason: str, variable: str, rule: str) -> PortUnavailableError:
    return PortUnavailableError(reason, f"{variable} {rule}")


def _endpoint(variable: str, value: str, *, local: bool) -> str:
    try:
        parts = urlsplit(value)
        usable = parts.scheme in {"http", "https"} and bool(parts.hostname)
        has_user = parts.username is not None or parts.password is not None
    except ValueError:
        raise _refuse(_CONFIG, variable, "must be an http or https URL") from None
    if has_user:
        raise _refuse(_STATIC, variable, "must not carry a user or password")
    if not usable or parts.query or parts.fragment:
        raise _refuse(_CONFIG, variable, "must be an http or https URL")
    if not local and parts.scheme != "https":
        raise _refuse(_CONFIG, variable, "must use https when NS_ENV is not local")
    return value


def load_objectstore_settings(environ: Mapping[str, str], *, env: str) -> ObjectStoreSettings:
    """Validate ``environ`` for ``env`` (pass ``Settings.env``)."""
    local = env == "local"
    values = _upper(environ)

    def read(name: str) -> str | None:
        return values.get(name) or None

    if not local:
        for name in sorted(values):
            if name.startswith(_KEY_PREFIXES) and any(word in name for word in _KEY_WORDS):
                raise _refuse(_STATIC, name, "is allowed only when NS_ENV is local")
        # The SDK reads the process environment itself, so look there as well.
        if read("STORAGE_EMULATOR_HOST") or os.environ.get("STORAGE_EMULATOR_HOST"):
            raise _refuse(_CONFIG, "STORAGE_EMULATOR_HOST", "must be unset outside NS_ENV=local")
        if read("NS_OBJECTSTORE_GCS_API_ENDPOINT"):
            raise _refuse(
                _CONFIG, "NS_OBJECTSTORE_GCS_API_ENDPOINT", "is allowed only when NS_ENV is local"
            )

    s3_endpoint = read("NS_OBJECTSTORE_S3_ENDPOINT_URL")
    if s3_endpoint is not None:
        s3_endpoint = _endpoint("NS_OBJECTSTORE_S3_ENDPOINT_URL", s3_endpoint, local=local)
    gcs_endpoint = read("NS_OBJECTSTORE_GCS_API_ENDPOINT")
    if gcs_endpoint is not None:
        gcs_endpoint = _endpoint("NS_OBJECTSTORE_GCS_API_ENDPOINT", gcs_endpoint, local=local)
    path_style = read("NS_OBJECTSTORE_S3_FORCE_PATH_STYLE")
    if path_style is not None and path_style.lower() not in _BOOLEANS:
        raise _refuse(_CONFIG, "NS_OBJECTSTORE_S3_FORCE_PATH_STYLE", "must be true or false")

    return ObjectStoreSettings(
        s3_endpoint_url=s3_endpoint or (LOCAL_S3_ENDPOINT if local else None),
        s3_region=read("NS_OBJECTSTORE_S3_REGION") or ("us-east-1" if local else None),
        s3_force_path_style=local if path_style is None else _BOOLEANS[path_style.lower()],
        gcs_project=read("NS_OBJECTSTORE_GCS_PROJECT") or ("local" if local else None),
        gcs_api_endpoint=gcs_endpoint or (LOCAL_GCS_ENDPOINT if local else None),
    )


def bucket_name(environ: Mapping[str, str], purpose: str) -> str:
    """The bucket ``purpose`` reads or writes; ``ValueError`` for an unknown purpose."""
    if purpose not in PURPOSES:
        raise ValueError(f"unknown object store purpose {purpose!r}; expected one of {PURPOSES}")
    variable, default = _QUARANTINE if purpose == "quarantine" else _ARCHIVE
    name = _upper(environ).get(variable, default)
    if len(name) < 3:
        raise _refuse(_CONFIG, variable, "must be at least 3 characters")
    return name
