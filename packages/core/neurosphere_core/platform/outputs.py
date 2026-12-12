"""Platform outputs: the names and identifiers a provisioned platform hands to the product.

Consumed by PRP-96 Helm values, emitted by PRP-97 Terraform/OpenTofu. The model carries NAMES and
identifiers only (endpoints, role or service-account identifiers, bucket, topic and secret names),
never a secret value: a key that looks like one is refused, and the model's own field names are
checked at import. ``outputs.schema.json`` is the JSON Schema of ``PlatformOutputs``; regenerate it
with ``uv run python -m neurosphere_core.platform.outputs --write`` (``--check`` exits 1 on drift).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator

from neurosphere_core.platform._names import DeploymentTarget

__all__ = [
    "FORBIDDEN_NAME_PARTS",
    "SCHEMA_PATH",
    "PlatformOutputs",
    "assert_no_secret_fields",
    "schema_text",
]

SCHEMA_PATH = "packages/core/neurosphere_core/platform/outputs.schema.json"
REGENERATE_COMMAND = "uv run python -m neurosphere_core.platform.outputs --write"

# A field or key whose name contains one of these looks like it holds a secret value.
FORBIDDEN_NAME_PARTS: tuple[str, ...] = (
    "password",
    "secret_value",
    "connection_string",
    "access_key",
    "client_secret",
    "token",
)


def _looks_secret(name: str) -> bool:
    lowered = name.lower()
    return any(part in lowered for part in FORBIDDEN_NAME_PARTS)


class PlatformOutputs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    platform: DeploymentTarget
    region: str | None = None
    api_base_url: str | None = None
    document_store_host: str | None = None
    broker_bootstrap: str | None = None
    object_store_endpoint: str | None = None
    oidc_issuer: str | None = None
    otlp_endpoint: str | None = None
    api_identity: str | None = None
    """Role ARN, service-account or managed-identity identifier of the API workload."""
    workers_identity: str | None = None
    """Role ARN, service-account or managed-identity identifier of the worker workloads."""
    bucket_names: tuple[str, ...] = ()
    topic_names: tuple[str, ...] = ()
    secret_names: tuple[str, ...] = ()
    """Names of secret entries (references); never their values."""

    @model_validator(mode="before")
    @classmethod
    def _refuse_secret_looking_keys(cls, data: Any) -> Any:
        if isinstance(data, Mapping):
            for key in data:
                if isinstance(key, str) and _looks_secret(key):
                    raise ValueError(f"platform outputs carry names only, not values: {key!r}")
        return data


def assert_no_secret_fields() -> None:
    """Fail when a field of ``PlatformOutputs`` is named like a secret value."""
    bad = [name for name in PlatformOutputs.model_fields if _looks_secret(name)]
    if bad:
        raise RuntimeError(f"PlatformOutputs has secret-looking fields: {bad}")


assert_no_secret_fields()


def schema_text() -> str:
    return json.dumps(PlatformOutputs.model_json_schema(), indent=2) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate outputs.schema.json.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true", help="write the schema file")
    group.add_argument("--check", action="store_true", help="exit 1 when the file has drifted")
    args = parser.parse_args(argv)
    target = Path(__file__).resolve().parent / "outputs.schema.json"
    text = schema_text()
    if args.write:
        target.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {SCHEMA_PATH}")
        return 0
    current = target.read_text(encoding="utf-8") if target.exists() else ""
    if json.loads(current or "null") != json.loads(text):
        print(f"{SCHEMA_PATH} is stale; run: {REGENERATE_COMMAND}", file=sys.stderr)
        return 1
    print(f"{SCHEMA_PATH} is up to date")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
