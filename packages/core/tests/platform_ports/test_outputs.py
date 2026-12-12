"""PRP-85 item 4: platform outputs carry names only and the schema file matches the model."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from neurosphere_core.platform import DeploymentTarget
from neurosphere_core.platform.outputs import (
    FORBIDDEN_NAME_PARTS,
    REGENERATE_COMMAND,
    PlatformOutputs,
    assert_no_secret_fields,
    schema_text,
)
from pydantic import ValidationError

SCHEMA_FILE = Path(__file__).resolve().parents[2] / "neurosphere_core/platform/outputs.schema.json"

VALID = {
    "platform": "aws",
    "region": "us-east-1",
    "broker_bootstrap": "b-1.example.kafka.us-east-1.amazonaws.com:9098",
    "object_store_endpoint": "https://s3.us-east-1.amazonaws.com",
    "oidc_issuer": "https://cognito-idp.us-east-1.amazonaws.com/pool",
    "api_identity": "arn:aws:iam::123456789012:role/ns-api",
    "workers_identity": "arn:aws:iam::123456789012:role/ns-workers",
    "bucket_names": ["ns-archive", "ns-quarantine"],
    "topic_names": ["ns-ingest", "ns-siem"],
    "secret_names": ["ns/connectors/foundry"],
}


def test_valid_example_validates() -> None:
    outputs = PlatformOutputs.model_validate(VALID)
    assert outputs.platform is DeploymentTarget.AWS
    assert outputs.bucket_names == ("ns-archive", "ns-quarantine")
    assert outputs.secret_names == ("ns/connectors/foundry",)


def test_outputs_are_frozen() -> None:
    outputs = PlatformOutputs.model_validate(VALID)
    with pytest.raises(ValidationError):
        outputs.region = "eu-west-1"  # type: ignore[misc]


@pytest.mark.parametrize("key", ["password", "connection_string", "client_secret", "access_key"])
def test_secret_looking_key_is_refused(key: str) -> None:
    with pytest.raises(ValidationError, match="names only"):
        PlatformOutputs.model_validate({**VALID, key: "x"})


def test_unknown_extra_key_is_refused() -> None:
    with pytest.raises(ValidationError):
        PlatformOutputs.model_validate({**VALID, "anything_else": "x"})


def test_no_field_is_named_like_a_secret_value() -> None:
    assert_no_secret_fields()
    for name in PlatformOutputs.model_fields:
        assert not any(part in name.lower() for part in FORBIDDEN_NAME_PARTS), name


def test_schema_file_matches_model() -> None:
    assert SCHEMA_FILE.is_file(), f"schema missing; run: {REGENERATE_COMMAND}"
    on_disk = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    assert on_disk == PlatformOutputs.model_json_schema(), f"stale; run: {REGENERATE_COMMAND}"
    assert on_disk == json.loads(schema_text())
    assert on_disk["additionalProperties"] is False
