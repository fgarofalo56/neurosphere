"""PRP-83 item 1: approved-region policy and its enforcement in ``DomainAdmin``."""

from __future__ import annotations

import pytest
from neurosphere_contracts.admin.v1.domain_definition import DomainDefinition
from neurosphere_core.admin import InMemoryAdminConfigRepository
from neurosphere_core.admin.platform import DomainAdmin
from neurosphere_core.errors import InvalidSchemaError
from neurosphere_core.residency import (
    REASON_NOT_APPROVED,
    REASON_WRONG_CLOUD,
    ApprovedRegions,
    region_cloud,
)

CUSTOMER = "contoso"
ACTOR = "commercial:contoso:entra:person:p-" + "0c" * 32
FINANCE = "commercial:contoso:neurosphere:domain:finance"
GOV_FINANCE = "government:contoso:neurosphere:domain:finance"


def _body(domain_id: str = FINANCE, region: str = "eastus2") -> DomainDefinition:
    return DomainDefinition.model_validate(
        {
            "schema_version": "1.0.0",
            "domain_id": domain_id,
            "display_name": "Finance",
            "classification": "confidential",
            "residency_region": region,
            "status": "active",
            "is_control_domain": False,
        }
    )


def test_unset_and_blank_do_not_enforce() -> None:
    for raw in (None, "", "   "):
        policy = ApprovedRegions.parse(raw)
        assert not policy.enforced
        assert policy.check("commercial", "usgovvirginia") is None
        assert policy.within("commercial", "eastus2") == "unknown"


def test_parse_normalises_and_counts_invalid_entries() -> None:
    policy = ApprovedRegions.parse(" EastUS2, westus3 ,,bad region!,")
    assert policy.enforced
    assert policy.regions == frozenset({"eastus2", "westus3"})
    assert policy.invalid_entries == 1


def test_a_set_value_with_no_valid_region_refuses_everything() -> None:
    policy = ApprovedRegions.parse("!!!")
    assert policy.enforced and not policy.regions
    assert policy.check("commercial", "eastus2") == REASON_NOT_APPROVED


def test_check_reasons() -> None:
    policy = ApprovedRegions.parse("eastus2,usgovvirginia")
    assert policy.check("commercial", "eastus2") is None
    assert policy.check("commercial", "westus3") == REASON_NOT_APPROVED
    # wrong cloud wins whatever the set says
    assert policy.check("commercial", "usgovvirginia") == REASON_WRONG_CLOUD
    assert policy.check("government", "eastus2") == REASON_WRONG_CLOUD
    assert policy.check("government", "usgovvirginia") is None
    assert policy.within("commercial", "westus3") == "false"
    assert policy.within("commercial", "eastus2") == "true"


def test_region_cloud_prefixes() -> None:
    assert region_cloud("usdodeast") == "government"
    assert region_cloud("usgovtexas") == "government"
    assert region_cloud("eastus2") == "commercial"


def test_from_environ(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ApprovedRegions.from_environ({"NS_RESIDENCY_APPROVED_REGIONS": "eastus2"}).enforced
    monkeypatch.setenv("NS_RESIDENCY_APPROVED_REGIONS", "westus3")
    assert ApprovedRegions.from_environ().regions == frozenset({"westus3"})
    monkeypatch.delenv("NS_RESIDENCY_APPROVED_REGIONS")
    assert not ApprovedRegions.from_environ().enforced


async def test_create_outside_the_set_is_refused_and_stores_nothing() -> None:
    repo = InMemoryAdminConfigRepository(cloud="commercial")
    admin = DomainAdmin(repo, cloud="commercial", residency=ApprovedRegions.parse("eastus2"))
    with pytest.raises(InvalidSchemaError) as caught:
        await admin.create(CUSTOMER, _body(region="westus3"), updated_by=ACTOR)
    assert caught.value.reason == REASON_NOT_APPROVED
    assert "westus3" not in str(caught.value) and "eastus2" not in str(caught.value)
    assert repo._docs == {}  # pyright: ignore[reportPrivateUsage]


async def test_wrong_cloud_regions_are_refused_both_ways() -> None:
    commercial = DomainAdmin(
        InMemoryAdminConfigRepository(cloud="commercial"),
        cloud="commercial",
        residency=ApprovedRegions.parse("eastus2,usgovvirginia"),
    )
    with pytest.raises(InvalidSchemaError) as caught:
        await commercial.create(CUSTOMER, _body(region="usgovvirginia"), updated_by=ACTOR)
    assert caught.value.reason == REASON_WRONG_CLOUD
    government = DomainAdmin(
        InMemoryAdminConfigRepository(cloud="government"),
        cloud="government",
        residency=ApprovedRegions.parse("eastus2,usgovvirginia"),
    )
    with pytest.raises(InvalidSchemaError) as caught:
        await government.create(CUSTOMER, _body(GOV_FINANCE, "eastus2"), updated_by=ACTOR)
    assert caught.value.reason == REASON_WRONG_CLOUD


async def test_unset_policy_behaves_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NS_RESIDENCY_APPROVED_REGIONS", raising=False)
    admin = DomainAdmin(InMemoryAdminConfigRepository(cloud="commercial"), cloud="commercial")
    write = await admin.create(CUSTOMER, _body(region="anywhere1"), updated_by=ACTOR)
    assert write.control_registered


async def test_default_policy_comes_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NS_RESIDENCY_APPROVED_REGIONS", "eastus2")
    admin = DomainAdmin(InMemoryAdminConfigRepository(cloud="commercial"), cloud="commercial")
    with pytest.raises(InvalidSchemaError):
        await admin.create(CUSTOMER, _body(region="westus3"), updated_by=ACTOR)
    assert (await admin.create(CUSTOMER, _body(), updated_by=ACTOR)).control_registered


async def test_report_marks_existing_domains() -> None:
    repo = InMemoryAdminConfigRepository(cloud="commercial")
    loose = DomainAdmin(repo, cloud="commercial", residency=ApprovedRegions())
    await loose.create(CUSTOMER, _body(region="westus3"), updated_by=ACTOR)
    unset = await loose.residency_report(CUSTOMER)
    assert unset.policy == "unset" and {d.within_policy for d in unset.domains} == {"unknown"}
    strict = DomainAdmin(repo, cloud="commercial", residency=ApprovedRegions.parse("eastus2"))
    report = await strict.residency_report(CUSTOMER)
    assert report.policy == "enforced" and report.approved_regions == ("eastus2",)
    by_id = {d.domain_id: d.within_policy for d in report.domains}
    assert by_id[FINANCE] == "false"
    assert report.content_store is None


def test_the_domain_admin_is_the_only_domain_writer() -> None:
    """Every ``admin_config`` domain write goes through ``DomainAdmin.create`` (its ``_check``)."""
    from pathlib import Path

    roots = [Path(__file__).parents[2] / "neurosphere_core"]
    api = Path(__file__).parents[4] / "services" / "api" / "neurosphere_api"
    workers = Path(__file__).parents[4] / "services" / "workers" / "neurosphere_workers"
    writers: set[str] = set()
    for root in [*roots, api, workers]:
        for path in root.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if "DOMAIN_KIND," in text and ".create(" in text:
                writers.add(path.name)
    assert writers == {"domains.py"}
