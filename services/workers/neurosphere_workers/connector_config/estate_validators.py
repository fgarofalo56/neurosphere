"""Generic settings validators of the estate connector kinds (PRP-117 item 3, clarification 7).

One :class:`~neurosphere_core.admin.connectors.ConnectorKindValidator` per installed connector
descriptor, built from its ``SettingSpec`` map: a connector PRP never edits ``validators.py``. The
API imports ``VALIDATORS`` (and so this module), so it must stay light and must never fail:

* it reads the entry point group ``neurosphere.connectors`` itself and imports neither the runner
  package, ``httpx``/``httpcore`` nor an Azure client (the descriptor objects are plain data);
* one package that fails to import, declares a kind other than its entry name or appears twice is
  skipped (the runner records the same refusal at its own start); the other kinds keep working.

Refused, each with a JSON pointer and a machine reason (never a value): an unsupported cloud, a
credential kind the descriptor does not accept, an unknown setting, a wrong type or out-of-bounds
value, a missing required setting (not for ``not_built`` descriptors, which have no built
connector to configure), and for ``emits_events`` descriptors a missing ``producer_id``,
``source_id`` or ``producer_vault_uri``. The runner-reserved settings are accepted for every
estate kind: ``interval_seconds`` between the descriptor minimum and the runner maximum, the two
producer identifiers as short strings, and the two Key Vault secret identifiers on the deployment
cloud's vault host (a DNS-label match, never a substring).
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable, Mapping
from importlib.metadata import EntryPoint, entry_points
from typing import Any, Final

from neurosphere_connector import ConnectorDescriptor, SettingSpec
from neurosphere_connector.descriptor import MAX_INTERVAL_SECONDS, RESERVED_SETTING_KEYS
from neurosphere_contracts.admin.v1.connector_config import ConnectorConfig
from neurosphere_core.admin.connectors import ConnectorKindValidator, KindCheck
from neurosphere_core.admin.connectors.references import parse_key_vault_secret
from neurosphere_core.admin.models import CloudName as CloudLiteral

from neurosphere_workers.connector_config.stored import refuse

__all__ = [
    "CLOUD_UNSUPPORTED",
    "DESCRIPTOR_GROUP",
    "ESTATE_VALIDATORS",
    "build_estate_validators",
    "estate_validator",
    "load_descriptors",
]

_log = logging.getLogger("neurosphere_workers.connector_config")
DESCRIPTOR_GROUP: Final = "neurosphere.connectors"
CLOUD_UNSUPPORTED: Final = "connector_cloud_unsupported"
_UNKNOWN: Final = "connector_setting_unknown"
_TYPE: Final = "connector_setting_type_invalid"
_BOUNDS: Final = "connector_setting_out_of_bounds"
_MISSING: Final = "connector_setting_missing"
_CREDENTIAL_KIND: Final = "connector_credential_kind_unsupported"
_ID_MAX: Final = 128
_VAULT_KEYS: Final = ("pseudonym_salt_uri", "producer_vault_uri")


def load_descriptors(source: Iterable[EntryPoint] | None = None) -> dict[str, ConnectorDescriptor]:
    """Installed descriptors by kind; anything unusable is skipped, never raised."""
    try:
        entries = list(source) if source is not None else list(entry_points(group=DESCRIPTOR_GROUP))
    except Exception:
        return {}
    duplicated = {name for name, n in Counter(e.name for e in entries).items() if n > 1}
    found: dict[str, ConnectorDescriptor] = {}
    for entry in entries:
        if entry.name in duplicated:
            continue
        try:
            obj = entry.load()
        except Exception:  # a broken package must not stop the API from starting
            _log.warning(
                "connector descriptor not loaded; its kind has no validator",
                extra={"event": "worker.connector_validator_skipped", "connector_kind": entry.name},
            )
            continue
        if isinstance(obj, ConnectorDescriptor) and obj.kind == entry.name:
            found[entry.name] = obj
    return found


def _plain(value: Any) -> Any:
    return getattr(value, "root", value)


def _check_spec(key: str, spec: SettingSpec, value: Any) -> None:
    pointer = f"/settings/{key}"
    if spec.type == "string":
        if not isinstance(value, str):
            raise refuse(pointer, _TYPE)
        if len(value) > spec.max_length or (spec.required and not value):
            raise refuse(pointer, _BOUNDS)
    elif spec.type == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise refuse(pointer, _TYPE)
        if (spec.min_value is not None and value < spec.min_value) or (
            spec.max_value is not None and value > spec.max_value
        ):
            raise refuse(pointer, _BOUNDS)
    elif not isinstance(value, bool):
        raise refuse(pointer, _TYPE)


def _check_reserved(
    key: str, value: Any, descriptor: ConnectorDescriptor, cloud: CloudLiteral
) -> None:
    pointer = f"/settings/{key}"
    if key == "interval_seconds":
        if isinstance(value, bool) or not isinstance(value, int):
            raise refuse(pointer, _TYPE)
        if not descriptor.min_interval_seconds <= value <= MAX_INTERVAL_SECONDS:
            raise refuse(pointer, _BOUNDS)
    elif key in _VAULT_KEYS:
        if not isinstance(value, str):
            raise refuse(pointer, _TYPE)
        # Parses the secret identifier and compares the vault host as DNS labels for ``cloud``.
        parse_key_vault_secret(value, cloud, pointer=pointer)
    else:  # producer_id, source_id
        if not isinstance(value, str):
            raise refuse(pointer, _TYPE)
        if not 1 <= len(value) <= _ID_MAX:
            raise refuse(pointer, _BOUNDS)


def estate_validator(descriptor: ConnectorDescriptor) -> ConnectorKindValidator:
    """The validator of one descriptor (a closure over its static data)."""

    def validate(config: ConnectorConfig, *, cloud: CloudLiteral) -> KindCheck:
        if cloud not in descriptor.supported_clouds:
            raise refuse("/connector_kind", CLOUD_UNSUPPORTED)
        credential = config.credential
        if credential is None or credential.kind not in descriptor.credential_kinds:
            raise refuse("/credential/kind", _CREDENTIAL_KIND)
        values = {key: _plain(value) for key, value in config.settings.items()}
        for key, value in values.items():
            spec = descriptor.settings.get(key)
            if spec is not None:
                _check_spec(key, spec, value)
            elif key in RESERVED_SETTING_KEYS:
                _check_reserved(key, value, descriptor, cloud)
            else:
                raise refuse(f"/settings/{key}", _UNKNOWN)
        if descriptor.status != "not_built":
            for key, spec in descriptor.settings.items():
                if spec.required and key not in values:
                    raise refuse(f"/settings/{key}", _MISSING)
        if descriptor.emits_events:
            for key in ("producer_id", "source_id", "producer_vault_uri"):
                if key not in values:
                    raise refuse(f"/settings/{key}", _MISSING)
        producer, source = values.get("producer_id"), values.get("source_id")
        return KindCheck(
            producer_id=producer if isinstance(producer, str) else None,
            source_id=source if isinstance(source, str) else None,
        )

    return validate


def build_estate_validators(
    descriptors: Mapping[str, ConnectorDescriptor],
) -> dict[str, ConnectorKindValidator]:
    return {kind: estate_validator(d) for kind, d in descriptors.items()}


#: ``connector_kind`` -> validator of every installed estate descriptor, read once at import.
ESTATE_VALIDATORS: Final[dict[str, ConnectorKindValidator]] = build_estate_validators(
    load_descriptors()
)
