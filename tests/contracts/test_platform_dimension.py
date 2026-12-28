"""PRP-86 item 1: the platform dimension of the capability matrix and the deployment manifest.

* The widened ``region`` patterns (Clarification 2, owner decision D-4) accept every region
  value that was valid before (every Azure value in the shipped capability data and the
  examples, checked against the old pattern too) and every AWS and Google Cloud region code
  listed by the providers on 2026-12-21:
  https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html (34 codes;
  ``sa-west-1`` appears on the EKS, RDS, S3 and Secrets Manager endpoint pages, e.g.
  https://docs.aws.amazon.com/general/latest/gr/eks.html) and
  https://docs.cloud.google.com/compute/docs/regions-zones (43 regions).
* Government isolation: ``government`` only with ``azure``; no Government-looking region on a
  non-Azure platform; no ``cn-`` region on AWS. JSON Schema and ``validators.py`` agree.
* Row ids: an Azure row (platform absent or ``azure``) derives the id it derived before; a
  non-Azure row is prefixed with its platform.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from contract_support import REPO_ROOT, load_schema, schema_errors, valid_cases
from neurosphere_contracts.deployment.v1.capability_matrix_entry import CapabilityMatrixEntry
from neurosphere_contracts.deployment.v1.deployment_manifest import DeploymentManifest
from pydantic import ValidationError
from validators import capability_row_id, check_capability_matrix, check_deployment_manifest

ROW_SCHEMA = "deployment/v1/capability-matrix-entry.schema.json"
MANIFEST_SCHEMA = "deployment/v1/deployment-manifest.schema.json"
BASELINE = REPO_ROOT / "tests/contracts/fixtures/v1-baseline"
DATA_DIR = REPO_ROOT / "packages/core/neurosphere_core/capabilities/data"

AWS_REGIONS = (
    "us-east-1 us-east-2 us-west-1 us-west-2 af-south-1 ap-east-1 ap-south-2 ap-southeast-3 "
    "ap-southeast-5 ap-southeast-4 ap-south-1 ap-southeast-6 ap-northeast-3 ap-northeast-2 "
    "ap-southeast-1 ap-southeast-2 ap-east-2 ap-southeast-7 ap-northeast-1 ca-central-1 "
    "ca-west-1 eu-central-1 eu-west-1 eu-west-2 eu-south-1 eu-west-3 eu-south-2 eu-north-1 "
    "eu-central-2 il-central-1 mx-central-1 me-south-1 me-central-1 sa-east-1 sa-west-1"
).split()
GCP_REGIONS = (
    "africa-south1 asia-east1 asia-east2 asia-northeast1 asia-northeast2 asia-northeast3 "
    "asia-south1 asia-south2 asia-southeast1 asia-southeast2 asia-southeast3 "
    "australia-southeast1 australia-southeast2 europe-central2 europe-north1 europe-north2 "
    "europe-southwest1 europe-west1 europe-west2 europe-west3 europe-west4 europe-west6 "
    "europe-west8 europe-west9 europe-west10 europe-west12 me-central1 me-central2 me-west1 "
    "northamerica-northeast1 northamerica-northeast2 northamerica-south1 southamerica-east1 "
    "southamerica-west1 us-central1 us-east1 us-east4 us-east5 us-south1 us-west1 us-west2 "
    "us-west3 us-west4"
).split()
GOV_LOOKING = ("us-gov-west-1", "us-gov-east-1", "usgovvirginia", "usdodeast", "us-dod-x")


def _pattern(schema: dict[str, Any], pointer: tuple[str, ...]) -> str:
    node: Any = schema
    for part in pointer:
        node = node[part]
    return str(node["pattern"])


OLD_ROW = _pattern(
    yaml.safe_load((BASELINE / ROW_SCHEMA).read_text("utf-8")), ("properties", "region")
)
NEW_ROW = _pattern(load_schema(ROW_SCHEMA), ("properties", "region"))
OLD_MANIFEST = _pattern(
    yaml.safe_load((BASELINE / MANIFEST_SCHEMA).read_text("utf-8")), ("$defs", "region")
)
NEW_MANIFEST = _pattern(load_schema(MANIFEST_SCHEMA), ("$defs", "region"))


def _existing_region_values() -> set[str]:
    values: set[str] = set()
    for path in sorted(DATA_DIR.glob("*.yaml")):
        for row in yaml.safe_load(path.read_text("utf-8")) or []:
            if row.get("platform", "azure") == "azure":
                values.add(row["region"])
    for case in valid_cases():
        doc = case.load()
        if case.schema == ROW_SCHEMA:
            values.add(doc["region"])
        elif case.schema == MANIFEST_SCHEMA:
            values.update(doc["regions"])
    return values


EXISTING = sorted(_existing_region_values())


def test_corpus_is_not_empty() -> None:
    assert len(EXISTING) > 50
    assert len(AWS_REGIONS) == 35 and len(GCP_REGIONS) == 43


@pytest.mark.parametrize(("old", "new"), [(OLD_ROW, NEW_ROW), (OLD_MANIFEST, NEW_MANIFEST)])
def test_every_previously_valid_region_stays_valid(old: str, new: str) -> None:
    previously = [v for v in EXISTING if re.fullmatch(old, v)]
    assert previously
    assert [v for v in previously if not re.fullmatch(new, v)] == []
    # The old alternative is kept verbatim inside the new pattern (it only loosens).
    assert old.removeprefix("^").removesuffix("$").strip("()") in new


@pytest.mark.parametrize("new", [NEW_ROW, NEW_MANIFEST])
@pytest.mark.parametrize("region", AWS_REGIONS + GCP_REGIONS)
def test_every_listed_provider_region_is_accepted(new: str, region: str) -> None:
    assert re.fullmatch(new, region)


@pytest.mark.parametrize("bad", ["us-east-1\n", "US-EAST-1", "us_east_1", "-us", "us-", "a"])
def test_widened_region_still_refuses_malformed_values(bad: str) -> None:
    row = {**_row(platform="aws"), "region": bad}
    with pytest.raises(ValidationError):
        CapabilityMatrixEntry.model_validate(row)


def _row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "schema_version": "1.2.0",
        "service": "eks",
        "feature": "base",
        "cloud": "commercial",
        "platform": "aws",
        "region": "us-east-1",
        "sku": None,
        "availability": "available",
        "ga_status": "unverified",
        "authorization_scope": "none_claimed",
        "source_url": "https://docs.aws.amazon.com/general/latest/gr/eks.html",
        "observed_on": "2026-12-21",
        "notes": None,
    }
    row.update(overrides)
    row = {k: v for k, v in row.items() if v is not _ABSENT}
    row["id"] = capability_row_id(row)
    return row


_ABSENT = object()


def test_row_without_platform_keeps_its_id_and_validates() -> None:
    row = _row(platform=_ABSENT, service="fabric", region="eastus2")
    assert row["id"] == "fabric.base.commercial.eastus2.any"
    assert schema_errors(ROW_SCHEMA, row) == []
    assert CapabilityMatrixEntry.model_validate(row).platform == "azure"
    explicit = _row(platform="azure", service="fabric", region="eastus2")
    assert explicit["id"] == row["id"]


def test_every_shipped_azure_row_id_is_unchanged() -> None:
    for path in sorted(DATA_DIR.glob("*.yaml")):
        for raw in yaml.safe_load(path.read_text("utf-8")) or []:
            if raw.get("platform", "azure") != "azure":
                continue
            assert capability_row_id(raw) == raw["id"], (path.name, raw["id"])
            assert capability_row_id({**raw, "platform": "azure"}) == raw["id"]


def test_non_azure_row_id_is_prefixed() -> None:
    assert _row()["id"] == "aws.eks.base.commercial.us-east-1.any"
    assert _row(platform="gcp", service="gke", region="us-central1")["id"] == (
        "gcp.gke.base.commercial.us-central1.any"
    )


@pytest.mark.parametrize("platform", ["aws", "gcp", "kubernetes"])
def test_government_is_azure_only(platform: str) -> None:
    row = _row(platform=platform, cloud="government", region="usgovvirginia")
    assert any(e.validator == "const" for e in _leaves(schema_errors(ROW_SCHEMA, row)))
    assert any("government" in p for p in check_capability_matrix([row]))
    azure = _row(platform="azure", cloud="government", region="usgovvirginia", service="fabric")
    assert schema_errors(ROW_SCHEMA, azure) == []


@pytest.mark.parametrize("platform", ["aws", "gcp", "kubernetes"])
@pytest.mark.parametrize("region", GOV_LOOKING)
def test_non_azure_row_refuses_government_looking_region(platform: str, region: str) -> None:
    row = _row(platform=platform, region=region)
    assert schema_errors(ROW_SCHEMA, row), region
    assert any("Government" in p for p in check_capability_matrix([row]))


def test_aws_row_refuses_china_partition_region() -> None:
    row = _row(region="cn-north-1")
    assert schema_errors(ROW_SCHEMA, row)
    assert any("partition" in p for p in check_capability_matrix([row]))
    assert schema_errors(ROW_SCHEMA, _row(platform="gcp", region="cn-north-1")) == []


@pytest.mark.parametrize("platform", [_ABSENT, "azure"])
def test_azure_row_keeps_the_arm_region_form(platform: object) -> None:
    row = _row(platform=platform, service="fabric", region="us-east-1")
    assert schema_errors(ROW_SCHEMA, row)
    assert any("ARM" in p for p in check_capability_matrix([row]))
    manifest = _manifest(platform=platform, hosting_profile="aks", analytics_backend="fabric")
    assert schema_errors(MANIFEST_SCHEMA, manifest)
    assert any("ARM" in p for p in check_deployment_manifest(manifest))


def test_uniqueness_key_includes_platform() -> None:
    aws = _row(service="object_store", region="us-east-1")
    gcp = _row(platform="gcp", service="object_store", region="us-east-1")
    assert check_capability_matrix([aws, gcp]) == []
    assert any("duplicate" in p for p in check_capability_matrix([aws, copy.deepcopy(aws)]))


def _leaves(errors: list[Any]) -> list[Any]:
    out: list[Any] = []
    stack = list(errors)
    while stack:
        error = stack.pop()
        out.append(error)
        stack.extend(error.context or ())
    return out


MANIFESTS = {c.file.stem: c.load() for c in valid_cases() if c.schema == MANIFEST_SCHEMA}


def _manifest(**overrides: Any) -> dict[str, Any]:
    doc = copy.deepcopy(MANIFESTS["aws-eks-postgres-draft"])
    for key, value in overrides.items():
        if value is _ABSENT:
            doc.pop(key, None)
        else:
            doc[key] = value
    return doc


@pytest.mark.parametrize(
    "overrides",
    [
        {"cloud": "government", "regions": ["usgovvirginia"]},
        {"hosting_profile": "aks"},
        {"hosting_profile": "appservice"},
        {"analytics_backend": "fabric"},
        {"analytics_backend": "synapse"},
        {"platform": "gcp", "regions": ["us-central1"]},
        {"platform": _ABSENT, "regions": ["eastus2"]},
        {"regions": ["us-gov-west-1"]},
        {"regions": ["cn-north-1"]},
        {"platform": "gcp", "hosting_profile": "kubernetes", "regions": ["usgovvirginia"]},
    ],
    ids=lambda o: str({k: "<absent>" if v is _ABSENT else v for k, v in o.items()}),
)
def test_manifest_platform_rules_refused_by_schema_and_validator(
    overrides: dict[str, Any],
) -> None:
    doc = _manifest(**overrides)
    assert schema_errors(MANIFEST_SCHEMA, doc), overrides
    assert check_deployment_manifest(doc), overrides


@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"analytics_backend": "databricks"},
        {"hosting_profile": "kubernetes"},
        {"platform": "gcp", "hosting_profile": "gke", "regions": ["europe-west10"]},
        {"platform": "kubernetes", "hosting_profile": "kubernetes", "regions": ["onprem-dc1"]},
        {"platform": "azure", "hosting_profile": "kubernetes", "regions": ["eastus2"]},
        {
            "platform": "azure",
            "hosting_profile": "aks",
            "analytics_backend": "postgres",
            "regions": ["eastus2"],
        },
    ],
    ids=str,
)
def test_manifest_platform_combinations_accepted(overrides: dict[str, Any]) -> None:
    doc = _manifest(**overrides)
    assert schema_errors(MANIFEST_SCHEMA, doc) == []
    assert check_deployment_manifest(doc) == []
    DeploymentManifest.model_validate(doc)


def test_manifest_without_platform_is_unchanged() -> None:
    for name, doc in MANIFESTS.items():
        if "platform" in doc:
            continue
        assert schema_errors(MANIFEST_SCHEMA, doc) == [], name
        assert DeploymentManifest.model_validate(doc).platform == "azure"


def test_schemas_name_the_provider_sources() -> None:
    for rel in (ROW_SCHEMA, MANIFEST_SCHEMA):
        text = Path(REPO_ROOT / "packages/contracts/schemas" / rel).read_text("utf-8")
        for cited in SOURCES:
            assert re.search(re.escape(cited), text), (rel, cited)


SOURCES = (
    "https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html",
    "https://docs.cloud.google.com/compute/docs/regions-zones",
    "(observed 2026-12-21)",
)
