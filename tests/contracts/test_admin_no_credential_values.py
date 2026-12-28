"""No admin v1 contract can carry a credential value (PRP-37 item 1, A7).

The walker visits every property name declared anywhere in ``admin/v1`` (properties,
patternProperties and ``$defs`` bodies, at any depth) and fails on a name that looks like a
credential: a snake_case segment ``secret``, ``password``, ``passwd``, ``pwd``, ``token``,
``key``, ``apikey``, ``sas``, ``signature`` or ``connectionstring``. Explicit exceptions:

* ``secret_sha256``: a 64-hex digest (pattern-checked here), never the secret;
* ``ProducerSecretIssued.secret``: the response-only, shown-once producer secret (PRP-41);
* ``setting_key``: a lookup identifier, allowed only while it is enum-constrained;
* the PRP-86 ``CredentialReference`` members ``secret_arn``, ``secret_version_name``,
  ``kubernetes_secret_name``, ``kubernetes_secret_key`` and ``vault_key``: identifiers, allowed
  only on that schema and only while each has an anchored, bounded pattern and refuses every
  known credential format.

Every admin object also forbids additional properties, so a credential cannot be smuggled in
under an undeclared name.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest
from contract_support import iter_subschemas, load_schema, schema_files

ADMIN = tuple(rel for rel in schema_files() if rel.startswith("admin/v1/"))
CREDENTIAL_SEGMENTS = frozenset(
    {
        "secret",
        "password",
        "passwd",
        "pwd",
        "token",
        "key",
        "apikey",
        "sas",
        "signature",
        "connectionstring",
    }
)
# Run-together spellings (camelCase or no separator) of the multi-word credential names.
CREDENTIAL_SUBSTRINGS = (
    "connectionstring",
    "apikey",
    "password",
    "passwd",
    "clientsecret",
    "accesskey",
    "accountkey",
    "sastoken",
)
HASH_PATTERN = "^[0-9a-f]{64}$"
# (schema, JSON Pointer of the property) -> why it is not a credential value.
ALLOWED: dict[tuple[str, str], str] = {
    (
        "admin/v1/producer-secret-issued.schema.json",
        "/properties/secret",
    ): "response-only, shown once at issue or rotation (PRP-41); never stored or re-read",
    (
        "admin/v1/price-sheet-upload.schema.json",
        "/$defs/price_row/properties/token_meter",
    ): "a price meter for model tokens (provider, model, kind), not an auth token",
}
IDENTIFIER_NAMES = frozenset({"setting_key"})


def _declared_properties(rel: str) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """``(pointer, property name, property schema)`` for every declared property."""
    for sub in iter_subschemas(load_schema(rel)):
        for keyword in ("properties", "patternProperties"):
            members = sub.node.get(keyword)
            if isinstance(members, dict):
                for name, body in members.items():
                    yield f"{sub.pointer}/{keyword}/{name}", name, body


def credential_like(name: str) -> bool:
    segments = {s for s in re.split(r"[^a-z0-9]+", name.lower()) if s}
    joined = re.sub(r"[^a-z0-9]", "", name.lower())
    camel = {s.lower() for s in re.findall(r"[a-z0-9]+|[A-Z][a-z0-9]*", name)}
    return bool((segments | camel) & CREDENTIAL_SEGMENTS) or any(
        word in joined for word in CREDENTIAL_SUBSTRINGS
    )


def credential_findings(rel: str, schema: dict[str, Any] | None = None) -> list[str]:
    document = schema if schema is not None else load_schema(rel)
    findings = []
    for sub in iter_subschemas(document):
        for keyword in ("properties", "patternProperties"):
            members = sub.node.get(keyword)
            if not isinstance(members, dict):
                continue
            for name, body in members.items():
                pointer = f"{sub.pointer}/{keyword}/{name}"
                if not credential_like(name):
                    continue
                if name == "secret_sha256" and _is_hash(body, document):
                    continue
                if (rel, pointer) in ALLOWED:
                    continue
                if name in IDENTIFIER_NAMES and _enum_constrained(body):
                    continue
                if name == "secret_uri" and _is_vault_reference(body, document):
                    continue
                if _is_reference_identifier(rel, pointer, name, body):
                    continue
                findings.append(f"{rel}{pointer}")
    return findings


#: PRP-86 reference members whose names carry "secret" or "key" but hold an identifier (a secret
#: ARN, a secret version name, a Kubernetes Secret name or data key, a Vault field name).
REFERENCE_IDENTIFIERS = frozenset(
    {
        "secret_arn",
        "secret_version_name",
        "kubernetes_secret_name",
        "kubernetes_secret_key",
        "vault_key",
    }
)
CREDENTIAL_REFERENCE = "admin/v1/credential-reference.schema.json"


def _refuses_credential_formats(body: dict[str, Any]) -> bool:
    formats = [
        item["not"]["anyOf"]
        for item in body.get("allOf") or []
        if isinstance(item.get("not"), dict) and isinstance(item["not"].get("anyOf"), list)
    ]
    return any(len(f) >= 8 for f in formats)


def _is_reference_identifier(rel: str, pointer: str, name: str, body: dict[str, Any]) -> bool:
    """A PRP-86 member of CredentialReference itself: an anchored, bounded identifier grammar
    that also refuses every known credential format. Anywhere else the name is a finding."""
    pattern = str(body.get("pattern", ""))
    return (
        rel == CREDENTIAL_REFERENCE
        and pointer == f"/properties/{name}"
        and name in REFERENCE_IDENTIFIERS
        and pattern.startswith("^")
        and pattern.endswith("$")
        and isinstance(body.get("maxLength"), int)
        and _refuses_credential_formats(body)
    )


def _resolve_local(body: dict[str, Any], document: dict[str, Any]) -> dict[str, Any]:
    ref = body.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/$defs/"):
        return document["$defs"][ref.removeprefix("#/$defs/")]
    if isinstance(ref, str) and ref.startswith("common.schema.json#/$defs/"):
        return load_schema("admin/v1/common.schema.json")["$defs"][ref.rsplit("/", 1)[-1]]
    return body


def _is_hash(body: dict[str, Any], document: dict[str, Any]) -> bool:
    return _resolve_local(body, document).get("pattern") == HASH_PATTERN


def _is_vault_reference(body: dict[str, Any], document: dict[str, Any]) -> bool:
    """``secret_uri`` names a Key Vault secret identifier, pattern-bound to the vault hosts."""
    pattern = _resolve_local(body, document).get("pattern", "")
    return pattern.startswith("^https://") and "\\.vault\\.(azure\\.net|usgovcloudapi" in pattern


def _enum_constrained(body: dict[str, Any]) -> bool:
    return isinstance(body.get("enum"), list) or "const" in body


def test_admin_family_exists() -> None:
    assert "admin/v1/credential-reference.schema.json" in ADMIN
    assert len(ADMIN) == 18


@pytest.mark.parametrize("rel", ADMIN)
def test_no_property_can_hold_a_credential_value(rel: str) -> None:
    assert credential_findings(rel) == []


def test_allowlist_entries_exist() -> None:
    """A stale allowlist entry would silently allow a future field of the same name."""
    present = {
        (rel, pointer)
        for rel in ADMIN
        for pointer, _, _ in _declared_properties(rel)
        if (rel, pointer) in ALLOWED
    }
    assert set(ALLOWED) == present


@pytest.mark.parametrize(
    "name",
    [
        "client_secret",
        "secret",
        "api_key",
        "apiKey",
        "access_token",
        "password",
        "sas",
        "storage_connection_string",
        "connectionString",
        "signing_key",
    ],
)
def test_walker_catches_planted_credential_fields(name: str) -> None:
    planted = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"ok": {"type": "string"}, name: {"type": "string"}},
        "$defs": {"nested": {"type": "object", "properties": {name: {"type": "string"}}}},
    }
    findings = credential_findings("admin/v1/planted.schema.json", planted)
    assert len(findings) == 2, findings


def test_walker_allows_hash_but_not_plain_secret_sha256() -> None:
    hashed = {"properties": {"secret_sha256": {"type": "string", "pattern": HASH_PATTERN}}}
    assert credential_findings("admin/v1/x.schema.json", hashed) == []
    loose = {"properties": {"secret_sha256": {"type": "string"}}}
    assert credential_findings("admin/v1/x.schema.json", loose)


@pytest.mark.parametrize("name", sorted(REFERENCE_IDENTIFIERS))
def test_reference_identifiers_need_grammar_and_format_refusal(name: str) -> None:
    """PRP-86: a loose reference member, or one outside CredentialReference, is a finding."""
    shipped = load_schema(CREDENTIAL_REFERENCE)["properties"][name]
    assert _is_reference_identifier(CREDENTIAL_REFERENCE, f"/properties/{name}", name, shipped)
    loose = {"properties": {name: {"type": "string", "maxLength": 64}}}
    assert credential_findings(CREDENTIAL_REFERENCE, loose)
    no_refusal = {"properties": {name: {k: v for k, v in shipped.items() if k != "allOf"}}}
    assert credential_findings(CREDENTIAL_REFERENCE, no_refusal)
    elsewhere = {"properties": {name: shipped}}
    assert credential_findings("admin/v1/connector-config.schema.json", elsewhere)


def test_identifier_key_must_stay_enum_constrained() -> None:
    loose = {"properties": {"setting_key": {"type": "string"}}}
    assert credential_findings("admin/v1/x.schema.json", loose)
    closed = {"properties": {"setting_key": {"type": "string", "enum": ["copilot"]}}}
    assert credential_findings("admin/v1/x.schema.json", closed) == []


@pytest.mark.parametrize("rel", ADMIN)
def test_every_admin_object_is_closed(rel: str) -> None:
    open_objects = [
        sub.pointer or "/"
        for sub in iter_subschemas(load_schema(rel))
        if sub.node.get("type") == "object"
        and not sub.under_conditional
        and sub.node.get("additionalProperties") is not False
    ]
    assert not open_objects, open_objects
