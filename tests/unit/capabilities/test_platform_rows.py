"""PRP-86 item 4: the AWS and GCP capability rows (criterion 7).

Documentation facts read from the provider pages on 2026-12-21. Each row: platform aws or gcp,
commercial, ``authorization_scope: none_claimed``, a provider-owned ``source_url``, observed on
the fetch date, and an explicit region (never ``*``: no cited page says a service holds in
every region). Region sets are the ones the pages list.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlsplit

import pytest
from neurosphere_contracts.deployment.v1.capability_matrix_entry import CapabilityMatrixEntry
from neurosphere_core.capabilities import (
    AZURE_ONLY_SERVICES,
    CapabilityMatrix,
    DeploymentProfile,
    load_matrix,
    validate_profile,
)
from neurosphere_core.capabilities.validate import FeatureRequest

TODAY = date(2026, 12, 21)
PROVIDER_HOSTS = {
    "aws": {"docs.aws.amazon.com"},
    "gcp": {"docs.cloud.google.com", "cloud.google.com"},
}
AWS_34: set[str] = set(
    (
        "us-east-1 us-east-2 us-west-1 us-west-2 af-south-1 ap-east-1 ap-south-2 ap-southeast-3 "
        "ap-southeast-5 ap-southeast-4 ap-south-1 ap-southeast-6 ap-northeast-3 ap-northeast-2 "
        "ap-southeast-1 ap-southeast-2 ap-east-2 ap-southeast-7 ap-northeast-1 ca-central-1 "
        "ca-west-1 eu-central-1 eu-west-1 eu-west-2 eu-south-1 eu-west-3 eu-south-2 eu-north-1 "
        "eu-central-2 il-central-1 mx-central-1 me-south-1 me-central-1 sa-east-1"
    ).split()
)
GCP_43: set[str] = set(
    (
        "africa-south1 asia-east1 asia-east2 asia-northeast1 asia-northeast2 asia-northeast3 "
        "asia-south1 asia-south2 asia-southeast1 asia-southeast2 asia-southeast3 "
        "australia-southeast1 australia-southeast2 europe-central2 europe-north1 europe-north2 "
        "europe-southwest1 europe-west1 europe-west2 europe-west3 europe-west4 europe-west6 "
        "europe-west8 europe-west9 europe-west10 europe-west12 me-central1 me-central2 me-west1 "
        "northamerica-northeast1 northamerica-northeast2 northamerica-south1 southamerica-east1 "
        "southamerica-west1 us-central1 us-east1 us-east4 us-east5 us-south1 us-west1 us-west2 "
        "us-west3 us-west4"
    ).split()
)
EXPECTED_REGIONS: dict[tuple[str, str, str], set[str]] = {
    ("aws", "eks", "base"): AWS_34 | {"sa-west-1"},
    ("aws", "rds_postgresql", "base"): AWS_34 | {"sa-west-1"},
    ("aws", "msk", "base"): AWS_34,
    ("aws", "s3", "base"): AWS_34 | {"sa-west-1"},
    ("aws", "secrets_manager", "base"): AWS_34 | {"sa-west-1"},
    ("gcp", "gke", "base"): GCP_43,
    ("gcp", "cloud_sql_postgresql", "base"): GCP_43 - {"europe-north2"},
    ("gcp", "managed_kafka", "base"): GCP_43 - {"northamerica-south1", "asia-southeast3"},
    ("gcp", "cloud_storage", "base"): GCP_43,
    ("gcp", "secret_manager", "base"): {"global"},
    ("gcp", "secret_manager", "regional_secrets"): GCP_43 - {"europe-north1"},
}


@pytest.fixture(scope="module")
def matrix() -> CapabilityMatrix:
    return load_matrix(today=TODAY)


def _platform_rows(matrix: CapabilityMatrix) -> list[CapabilityMatrixEntry]:
    return [r for r in matrix if r.platform not in (None, "azure")]


def test_every_non_azure_row_is_cited_and_claims_nothing(matrix: CapabilityMatrix) -> None:
    rows = _platform_rows(matrix)
    assert len(rows) == 174 + 212
    for row in rows:
        assert row.platform in PROVIDER_HOSTS, row.id
        assert row.authorization_scope == "none_claimed", row.id
        assert row.cloud == "commercial", row.id
        assert row.region != "*", row.id
        assert row.observed_on == "2026-12-21", row.id
        assert row.schema_version == "1.2.0", row.id
        parts = urlsplit(row.source_url)
        assert parts.scheme == "https" and parts.hostname in PROVIDER_HOSTS[row.platform], row.id
        assert row.notes, row.id


def test_region_sets_match_the_provider_pages(matrix: CapabilityMatrix) -> None:
    found: dict[tuple[str, str, str], set[str]] = {}
    for row in _platform_rows(matrix):
        key = (str(row.platform), row.service, row.feature)
        found.setdefault(key, set()).add(row.region)
    assert found == EXPECTED_REGIONS


def test_no_non_azure_row_reuses_an_azure_service_key(matrix: CapabilityMatrix) -> None:
    assert not {r.service for r in _platform_rows(matrix)} & AZURE_ONLY_SERVICES
    azure = {r.service for r in matrix if r.platform in (None, "azure")}
    assert not {r.service for r in _platform_rows(matrix)} & azure


def test_only_documented_maturity_is_claimed(matrix: CapabilityMatrix) -> None:
    ga = {(r.service, r.feature) for r in _platform_rows(matrix) if r.ga_status == "ga"}
    assert ga == {("managed_kafka", "base"), ("secret_manager", "base")}
    assert all(r.availability == "available" for r in _platform_rows(matrix))
    assert not [r for r in _platform_rows(matrix) if "schema_registry" in r.feature]


def test_rds_row_says_the_list_is_whole_service(matrix: CapabilityMatrix) -> None:
    rds = [r for r in _platform_rows(matrix) if r.service == "rds_postgresql"]
    assert rds and all("Amazon RDS as a whole" in (r.notes or "") for r in rds)


def test_aws_profile_resolves_from_the_aws_rows(matrix: CapabilityMatrix) -> None:
    profile = DeploymentProfile(
        cloud="commercial",
        regions=("us-east-1", "sa-west-1"),
        platform="aws",
        hosting="eks",
        analytics="postgres",
        features=(
            FeatureRequest(service="msk", feature="base"),
            FeatureRequest(service="fabric", feature="base"),
        ),
    )
    result = validate_profile(profile, matrix=matrix, today=TODAY)
    by = {(r.service, r.region): r for r in result.results}
    assert by[("eks", "us-east-1")].status == "supported"
    assert "ga_unverified" in " ".join(by[("eks", "us-east-1")].warnings)
    assert by[("msk", "us-east-1")].status == "supported"
    # MSK is not listed for sa-west-1: unverified, never filled from another region or platform.
    assert by[("msk", "sa-west-1")].status == "disabled"
    assert by[("msk", "sa-west-1")].reason_code == "not_verified"
    assert by[("fabric", "us-east-1")].reason_code == "platform_not_supported"


def test_gcp_profile_reads_the_global_secret_manager_row(matrix: CapabilityMatrix) -> None:
    profile = DeploymentProfile(
        cloud="commercial",
        regions=("europe-north1",),
        platform="gcp",
        hosting="gke",
        analytics="postgres",
        features=(
            FeatureRequest(service="secret_manager", feature="base"),
            FeatureRequest(service="secret_manager", feature="regional_secrets"),
        ),
    )
    result = validate_profile(profile, matrix=matrix, today=TODAY)
    by = {(r.service, r.feature): r for r in result.results}
    assert by[("gke", "base")].status == "supported"
    assert by[("secret_manager", "base")].status == "supported"
    assert by[("secret_manager", "base")].row_id == "gcp.secret_manager.base.commercial.global.any"
    assert by[("secret_manager", "regional_secrets")].status == "disabled"
