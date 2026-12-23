"""PRP-86 item 2: capability loading and resolution with a platform (criteria 2 and 3).

Back-compat is proved against the pre-PRP-86 formulas (copied verbatim below): every shipped
Azure row keeps its id and its uniqueness key, and an Azure profile resolves exactly as it did,
including when the matrix also holds rows of other platforms.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
import yaml
from neurosphere_contracts.deployment.v1.capability_matrix_entry import CapabilityMatrixEntry
from neurosphere_core.capabilities import (
    AZURE_ONLY_SERVICES,
    PLATFORM_NOT_SUPPORTED,
    CapabilityMatrix,
    DeploymentProfile,
    MatrixLoadError,
    default_matrix,
    derive_row_id,
    load_matrix,
    row_key,
    validate_profile,
)
from neurosphere_core.capabilities.validate import FeatureRequest
from pydantic import ValidationError
from rows import entry, matrix, platform_row

TODAY = date(2026, 12, 21)


def _pre_prp86_row_id(row: CapabilityMatrixEntry) -> str:
    if row.sku is None:
        sku_part = "any"
    else:
        sku_part = re.sub(r"[^a-z0-9_-]+", "-", row.sku.lower()).strip("-") or "any"
    region_part = "any" if row.region == "*" else row.region
    return ".".join([row.service, row.feature, row.cloud, region_part, sku_part]).lower()


def _pre_prp86_row_key(row: CapabilityMatrixEntry) -> tuple[str, str, str, str, str | None]:
    sku = row.sku.lower() if row.sku is not None else None
    return (row.service, row.feature, row.cloud, row.region, sku)


def _azure_rows() -> list[CapabilityMatrixEntry]:
    return [r for r in load_matrix(today=TODAY) if r.platform in (None, "azure")]


def test_every_shipped_azure_row_keeps_its_id_and_key() -> None:
    rows = _azure_rows()
    assert len(rows) == 676  # 662 shipped plus the 14 PRP-135 text-embedding-3 rows
    for row in rows:
        assert row.id == _pre_prp86_row_id(row) == derive_row_id(row)
        assert row_key(row) == _pre_prp86_row_key(row)


def test_row_without_platform_loads_as_azure() -> None:
    raw = entry(cloud="commercial", region="eastus2")
    assert "platform" not in raw.model_fields_set
    assert raw.platform == "azure"
    assert derive_row_id(raw) == "fabric.base.commercial.eastus2.any"


def test_non_azure_ids_and_keys_are_prefixed() -> None:
    row = platform_row()
    assert row.id == "aws.eks.base.commercial.us-east-1.any"
    assert row_key(row) == ("aws", "eks", "base", "commercial", "us-east-1", None)


def test_same_key_on_two_platforms_is_not_a_duplicate() -> None:
    aws = platform_row(service="object_store")
    gcp = platform_row("gcp", service="object_store")
    assert len(matrix(aws, gcp)) == 2


@pytest.mark.parametrize(
    ("platform", "overrides", "needle"),
    [
        ("aws", {"cloud": "government", "region": "usgovvirginia"}, "only with platform azure"),
        ("gcp", {"cloud": "government", "region": "*"}, "only with platform azure"),
        ("aws", {"region": "us-gov-west-1"}, "Government-looking"),
        ("aws", {"region": "us-gov-east-1"}, "Government-looking"),
        ("gcp", {"region": "usgovvirginia"}, "Government-looking"),
        ("kubernetes", {"region": "usdodeast"}, "Government-looking"),
        ("aws", {"region": "cn-north-1"}, "aws partition"),
    ],
)
def test_loader_refuses_platform_boundary_breaks(
    platform: str, overrides: dict[str, str], needle: str
) -> None:
    with pytest.raises(MatrixLoadError, match=needle):
        matrix(platform_row(platform, **overrides))


@pytest.mark.parametrize("platform", [None, "azure"])
def test_loader_refuses_hyphenated_region_on_an_azure_row(platform: str | None) -> None:
    overrides = {"cloud": "commercial", "region": "us-east-1"}
    if platform is not None:
        overrides["platform"] = platform
    with pytest.raises(MatrixLoadError, match="ARM region"):
        matrix(entry(**overrides))


def test_loader_refuses_bad_rows_in_files(tmp_path: Path) -> None:
    directory = tmp_path
    row = platform_row(cloud="government", region="usgovvirginia").model_dump(mode="json")
    (directory / "bad.yaml").write_text(yaml.safe_dump([row]), encoding="utf-8")
    with pytest.raises(MatrixLoadError, match=r"bad\.yaml"):
        load_matrix(directory, today=TODAY)


AZURE_PROFILES = [
    {
        "cloud": "commercial",
        "regions": ("eastus2", "westus3"),
        "hosting": "aks",
        "analytics": "fabric",
    },
    {
        "cloud": "commercial",
        "regions": ("eastus2",),
        "hosting": "appservice",
        "analytics": "databricks",
        "allow_preview": True,
        "features": (FeatureRequest(service="apim", feature="llm_token_limit", sku="standard_v2"),),
    },
    {
        "cloud": "government",
        "regions": ("usgovvirginia", "usgovtexas"),
        "hosting": "aks",
        "analytics": "fabric",
    },
    {
        "cloud": "government",
        "regions": ("usgovarizona",),
        "hosting": "appservice",
        "analytics": "synapse",
        "features": (
            FeatureRequest(service="foundry", feature="base"),
            FeatureRequest(service="ai_search", feature="base"),
        ),
    },
]


@pytest.mark.parametrize("spec", AZURE_PROFILES, ids=lambda s: f"{s['cloud']}-{s['hosting']}")
def test_azure_profile_resolves_exactly_as_before(spec: dict[str, object]) -> None:
    implicit = validate_profile(DeploymentProfile(**spec), today=TODAY)  # type: ignore[arg-type]
    explicit = validate_profile(
        DeploymentProfile(**spec, platform="azure"),  # type: ignore[arg-type]
        today=TODAY,
    )
    assert implicit == explicit
    # Rows of other platforms in the matrix change nothing for an Azure profile.
    rows = [r for r in default_matrix() if r.platform in (None, "azure")]
    azure_only = validate_profile(
        DeploymentProfile(**spec),  # type: ignore[arg-type]
        matrix=CapabilityMatrix(rows=tuple(rows)),
        today=TODAY,
    )
    assert implicit == azure_only
    assert all(r.reason_code != PLATFORM_NOT_SUPPORTED for r in implicit.results)


def test_other_platform_row_never_fills_an_azure_gap() -> None:
    # The Azure aks row says unverified; an AWS "*" row for the same key must not help.
    azure = entry(
        service="aks",
        cloud="commercial",
        region="*",
        availability="unverified",
        ga_status="unverified",
    )
    aws = platform_row(service="aks", region="*", availability="available")
    fabric = entry(cloud="commercial", region="*")
    profile = DeploymentProfile(
        cloud="commercial", regions=("eastus2",), hosting="aks", analytics="fabric"
    )
    result = validate_profile(profile, matrix=matrix(azure, aws, fabric), today=TODAY)
    hosting = next(r for r in result.results if r.kind == "hosting")
    assert hosting.status == "disabled" and hosting.row_id == azure.id


AWS = {"cloud": "commercial", "regions": ("us-east-1",), "platform": "aws", "hosting": "eks"}


@pytest.mark.parametrize("analytics", ["fabric", "synapse", "databricks"])
def test_azure_only_analytics_on_aws_is_platform_not_supported(analytics: str) -> None:
    # Even with an Azure row for the backend in the matrix, nothing fills the gap.
    azure_rows = [entry(service=analytics, cloud="commercial", region="*")]
    profile = DeploymentProfile(**AWS, analytics=analytics)  # type: ignore[arg-type]
    result = validate_profile(
        profile, matrix=matrix(platform_row(region="*"), *azure_rows), today=TODAY
    )
    backend = next(r for r in result.results if r.kind == "analytics")
    assert backend.status == "disabled"
    assert backend.cause == "unavailable"
    assert backend.reason_code == PLATFORM_NOT_SUPPORTED
    assert backend.row_id is None
    assert backend.error is not None and backend.error.reason == PLATFORM_NOT_SUPPORTED


@pytest.mark.parametrize("service", ["apim", "foundry", "ai_search", "cosmos_db", "event_hubs"])
@pytest.mark.parametrize("platform", ["aws", "gcp", "kubernetes"])
def test_azure_only_feature_on_other_platform(service: str, platform: str) -> None:
    hosting = {"aws": "eks", "gcp": "gke", "kubernetes": "kubernetes"}[platform]
    region = {"aws": "us-east-1", "gcp": "us-central1", "kubernetes": "onprem-dc1"}[platform]
    profile = DeploymentProfile(
        cloud="commercial",
        regions=(region,),
        platform=platform,  # type: ignore[arg-type]
        hosting=hosting,  # type: ignore[arg-type]
        analytics="postgres",
        features=(FeatureRequest(service=service, feature="base"),),
    )
    result = validate_profile(profile, today=TODAY)
    feature = next(r for r in result.results if r.kind == "feature")
    assert feature.reason_code == PLATFORM_NOT_SUPPORTED
    assert service in AZURE_ONLY_SERVICES


def test_aws_hosting_resolves_from_aws_rows_only() -> None:
    eks = platform_row(region="us-east-1", availability="available", ga_status="ga")
    profile = DeploymentProfile(**AWS, analytics="postgres")  # type: ignore[arg-type]
    result = validate_profile(profile, matrix=matrix(eks), today=TODAY)
    hosting = next(r for r in result.results if r.kind == "hosting")
    assert hosting.status == "supported" and hosting.row_id == eks.id
    analytics = next(r for r in result.results if r.kind == "analytics")
    assert analytics.status == "disabled" and analytics.reason_code == "not_verified"
    assert "aws commercial us-east-1" in (analytics.reason or "")


def test_postgres_on_azure_is_unverified_until_rows_exist() -> None:
    profile = DeploymentProfile(
        cloud="commercial", regions=("eastus2",), hosting="aks", analytics="postgres"
    )
    result = validate_profile(profile, today=TODAY)
    analytics = next(r for r in result.results if r.kind == "analytics")
    assert analytics.status == "disabled" and analytics.reason_code == "not_verified"


@pytest.mark.parametrize(
    ("platform", "cloud", "regions"),
    [
        ("aws", "government", ("usgovvirginia",)),
        ("gcp", "government", ("usgovvirginia",)),
        ("kubernetes", "government", ("usgovtexas",)),
        ("aws", "commercial", ("us-gov-west-1",)),
        ("aws", "commercial", ("usgovvirginia",)),
        ("gcp", "commercial", ("us-dod-east",)),
        ("aws", "commercial", ("cn-north-1",)),
        ("aws", "commercial", ("global",)),
        ("aws", "commercial", ("US-EAST-1",)),
        ("aws", "commercial", ("us-east-1", "us-east-1")),
    ],
)
def test_profile_refuses_platform_boundary_breaks(
    platform: str, cloud: str, regions: tuple[str, ...]
) -> None:
    with pytest.raises(ValidationError):
        DeploymentProfile(
            cloud=cloud,  # type: ignore[arg-type]
            regions=regions,
            platform=platform,  # type: ignore[arg-type]
            hosting="kubernetes",
            analytics="postgres",
        )


def test_azure_profile_still_refuses_hyphenated_regions() -> None:
    with pytest.raises(ValidationError):
        DeploymentProfile(
            cloud="commercial", regions=("us-east-1",), hosting="aks", analytics="fabric"
        )
