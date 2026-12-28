"""PRP-95 criteria 1 to 3: the portable kinds, exact approved hosts and the Government rule."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_core.capabilities import CapabilityMatrix
from neurosphere_core.capabilities.validate import default_matrix
from neurosphere_core.copilot.models import create_adapter, resolve_adapters
from neurosphere_core.copilot.models.endpoints import (
    AdapterConfig,
    endpoint_problem,
    parse_approved_hosts,
    require_endpoint,
)
from neurosphere_core.copilot.models.gating import create_judge
from neurosphere_core.copilot.models.protocol import (
    ADAPTER_KINDS,
    PORTABLE_ADAPTER_KINDS,
    AdapterKind,
)
from neurosphere_core.errors import CapabilityUnavailableError
from pydantic import SecretStr

HOST = "models.example.internal"
URL = f"https://{HOST}/v1"
HOSTS = (HOST,)


def _config(kind: AdapterKind, **extra: Any) -> AdapterConfig:
    values: dict[str, Any] = {
        "kind": kind,
        "endpoint": URL,
        "model_id": "vendor/model-1:0",
        "model_feature": "model_example",
    }
    return AdapterConfig(**{**values, **extra})


def _matrix_with_row(service: str, platform: str, region: str) -> CapabilityMatrix:
    """The shipped matrix plus one synthetic row (test data, not a claim about any service)."""
    base = next(r for r in default_matrix().rows if r.platform == "aws")
    row = base.model_copy(
        update={
            "id": f"{platform}.{service}.model_example.commercial.{region}.any",
            "service": service,
            "feature": "model_example",
            "platform": platform,
            "region": region,
        }
    )
    return CapabilityMatrix(rows=(*default_matrix().rows, row))


@pytest.mark.parametrize("kind", PORTABLE_ADAPTER_KINDS)
@pytest.mark.parametrize("platform", ["azure", "aws", "gcp", "kubernetes"])
def test_each_kind_appears_once_with_a_reason_on_the_shipped_matrix(
    kind: AdapterKind, platform: str
) -> None:
    entries = resolve_adapters(
        cloud="commercial",
        region="us-east-1",
        configs=[_config(kind)],
        platform=platform,
        approved_hosts=HOSTS,
    )
    assert tuple(e.kind for e in entries) == ADAPTER_KINDS
    by = {e.kind: e for e in entries}
    assert by["fixture"].enabled
    assert not by[kind].enabled
    assert by[kind].reason_code == (
        "platform_not_supported" if platform == "azure" else "not_verified"
    )


def test_azure_without_a_portable_config_reports_the_same_three_kinds() -> None:
    entries = resolve_adapters(cloud="commercial", region="eastus2", configs=[])
    assert [e.kind for e in entries] == ["fixture", "approved_endpoint", "foundry_agent"]


@pytest.mark.parametrize("kind", ["approved_endpoint", "foundry_agent"])
def test_azure_rows_never_enable_an_azure_kind_off_azure(kind: AdapterKind) -> None:
    config = AdapterConfig(
        kind=kind,
        endpoint="https://ns-test.openai.azure.com",
        deployment="gpt-4o",
        model_feature="model_gpt_4o",
    )
    entries = resolve_adapters(
        cloud="commercial", region="eastus2", configs=[config], platform="aws"
    )
    entry = next(e for e in entries if e.kind == kind)
    assert (entry.enabled, entry.reason_code) == (False, "platform_not_supported")


@pytest.mark.parametrize(
    ("endpoint", "code"),
    [
        (f"https://evil.{HOST}/v1", "endpoint_not_approved"),
        (f"https://{HOST}.evil.example/v1", "endpoint_not_approved"),
        (f"https://evil{HOST}/v1", "endpoint_not_approved"),
        ("https://example.internal/v1", "endpoint_not_approved"),
        (f"https://{HOST}./v1", "endpoint_not_approved"),
        (f"http://{HOST}/v1", "endpoint_invalid"),
        (f"https://user:pw@{HOST}/v1", "endpoint_invalid"),
        (f"https://@{HOST}/v1", "endpoint_invalid"),
        (f"https://evil.example\\@{HOST}/v1", "endpoint_invalid"),
        (f"https://{HOST}/v1?next=x", "endpoint_invalid"),
        (f"https://{HOST}/v1#x", "endpoint_invalid"),
        (f"https://{HOST}:99999/v1", "endpoint_invalid"),
        ("https://[::1/v1", "endpoint_invalid"),
        ("", "endpoint_missing"),
    ],
)
def test_off_azure_only_an_exact_approved_https_host_is_accepted(endpoint: str, code: str) -> None:
    problem = endpoint_problem(
        "commercial",
        endpoint,
        kind="openai_compatible",
        platform="kubernetes",
        approved_hosts=HOSTS,
    )
    assert problem is not None and problem[0] == code
    with pytest.raises(CapabilityUnavailableError):
        require_endpoint(
            "commercial",
            endpoint,
            kind="openai_compatible",
            platform="kubernetes",
            approved_hosts=HOSTS,
        )


def test_an_exact_host_is_accepted_and_the_list_is_parsed() -> None:
    assert parse_approved_hosts(" A.example , ,b.example") == ("a.example", "b.example")
    assert parse_approved_hosts(None) == ()
    assert require_endpoint(
        "commercial",
        f"https://{HOST.upper()}:8443/v1/",
        kind="openai_compatible",
        platform="kubernetes",
        approved_hosts=HOSTS,
    ).endswith(":8443/v1")


@pytest.mark.parametrize("kind", PORTABLE_ADAPTER_KINDS)
@pytest.mark.parametrize("platform", ["azure", "aws"])
def test_government_always_refuses_the_portable_kinds(kind: AdapterKind, platform: str) -> None:
    problem = endpoint_problem(
        "government", URL, kind=kind, platform=platform, approved_hosts=HOSTS
    )
    assert problem is not None and problem[0] == "endpoint_cloud_mismatch"


def test_the_government_host_rule_is_unchanged() -> None:
    assert endpoint_problem("government", "https://ns.openai.azure.us") is None
    refused = endpoint_problem("government", "https://ns.openai.azure.com")
    assert refused is not None and refused[0] == "endpoint_cloud_mismatch"


def test_a_platform_row_enables_the_kind_and_the_installed_package_builds_it() -> None:
    (entry,) = [
        e
        for e in resolve_adapters(
            cloud="commercial",
            region="us-central1",
            configs=[_config("vertex")],
            matrix=_matrix_with_row("vertex_ai", "gcp", "us-central1"),
            platform="gcp",
            approved_hosts=HOSTS,
        )
        if e.kind == "vertex"
    ]
    assert entry.enabled, entry.reason

    class _Tokens:
        async def get_token(self, *scopes: str) -> Any:
            return type("T", (), {"token": SecretStr("x")})()

    adapter = create_adapter(entry, cloud="commercial", credential=_Tokens())
    assert adapter.descriptor.kind == "vertex"
    with pytest.raises(CapabilityUnavailableError) as refusal:
        create_adapter(entry, cloud="commercial")
    assert refusal.value.reason == "credential_required"
    with pytest.raises(CapabilityUnavailableError) as judge:
        create_judge(entry, cloud="commercial", credential=_Tokens())
    assert judge.value.reason == "judge_not_verified"


def test_a_model_id_is_required() -> None:
    entries = resolve_adapters(
        cloud="commercial",
        region="us-east-1",
        configs=[_config("bedrock", model_id=None)],
        platform="aws",
        approved_hosts=HOSTS,
    )
    assert next(e for e in entries if e.kind == "bedrock").reason_code == "model_id_missing"
