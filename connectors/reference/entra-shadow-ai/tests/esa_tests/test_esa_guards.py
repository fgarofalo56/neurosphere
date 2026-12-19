"""Models, manifest, verification grep, known list, hosts, conformance and the live gate
(PRP-126 items 2, 3 and 7)."""

from __future__ import annotations

import dataclasses
import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from neurosphere_connector import NotBuiltConnector
from neurosphere_connector.contract_kit import check_connector_contract
from neurosphere_connector_entra_shadow_ai import DESCRIPTOR, live_check
from neurosphere_connector_entra_shadow_ai.hosts import ALL_HOSTS, CLOUD_HOSTS
from neurosphere_connector_entra_shadow_ai.models import (
    GrantRow,
    RunKey,
    SignInRow,
    parse_grant,
    parse_sign_in,
)
from neurosphere_connector_entra_shadow_ai.reports import OutputGuardError, assert_aggregate_only
from neurosphere_connector_entra_shadow_ai.signals import SIGNALS, shipped_known_apps
from neurosphere_core.detections.shadow_ai.known_apps import KnownAiApps, KnownAppsError

from .esa_fakes import APP, TENANT, context, guid, sign_in

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "neurosphere_connector_entra_shadow_ai"
VERIFICATION = ROOT.parents[2] / "docs" / "connectors" / "verification" / "entra-shadow-ai.md"
PERSON_FIELDS = (
    "user_principal_name",
    "upn",
    "display_name",
    "email",
    "ip",
    "ip_address",
    "location",
    "device",
    "user_id",
    "principal_id",
)


def test_models_have_no_person_field() -> None:
    for model in (SignInRow, GrantRow):
        names = {f.name for f in dataclasses.fields(model)}
        assert not names & set(PERSON_FIELDS)


def test_the_parse_step_keeps_only_allowlisted_values() -> None:
    key = RunKey()
    raw = sign_in(APP.app_id, 3, datetime(2026, 12, 18, 9, tzinfo=UTC))
    row = parse_sign_in(raw, key)
    assert row is not None
    assert row.app_id == APP.app_id
    assert row.succeeded is True
    assert row.person_key is not None
    assert raw["userId"] not in repr(row)
    assert "SYNTHETIC" not in repr(row)
    assert "RunKey(<hidden>)" == repr(key)
    # The same person hashes differently in another run: nothing links runs.
    assert parse_sign_in(raw, RunKey()) != row
    assert parse_sign_in({"appId": "nope", "createdDateTime": "x"}, key) is None
    admin = parse_grant({"consentType": "AllPrincipals", "principalId": None}, key)
    assert admin == GrantRow("admin", None)
    assert parse_grant({"consentType": "Other"}, key) is None


def test_the_manifest_declares_no_write_capability_or_action() -> None:
    manifest = DESCRIPTOR.conformance_factory().manifest
    capabilities = {str(getattr(c, "value", c)) for c in manifest.capabilities}
    assert capabilities == {"usage_reports", "health_reporting"}
    assert DESCRIPTOR.mode == "read"
    assert not any("write" in c or "action" in c for c in capabilities)


def test_only_verified_sources_are_built() -> None:
    by_name = {s.name: s for s in SIGNALS}
    assert by_name["identity_sign_ins"].status == "built"
    assert by_name["consent_grants"].status == "built"
    discovery = by_name["cloud_app_discovery"]
    assert discovery.status == "not_built"
    assert "beta" in discovery.note and "2026-12-19" in discovery.note


def test_no_url_literal_or_host_is_missing_from_the_verification_file() -> None:
    text = VERIFICATION.read_text(encoding="utf-8")
    literal = re.compile(r"https?://[^\s\"'`)>]+")
    code = ""
    for path in PACKAGE.glob("*.py"):
        body = path.read_text(encoding="utf-8")
        code += body
        for found in literal.findall(body):
            assert found in text, f"{path.name}: {found} is not in the verification file"
    for host in DESCRIPTOR.allowed_hosts:
        assert host in text
    for scope in DESCRIPTOR.token_scopes:
        assert scope in text
    for path_literal in re.findall(r"/v1\.0/[A-Za-z0-9/]+", code):
        assert path_literal in text, f"{path_literal} is not in the verification file"
    assert "/beta/" not in code
    assert "dataDiscovery" not in code


def test_hosts_and_clouds_come_only_from_the_verification_file() -> None:
    text = VERIFICATION.read_text(encoding="utf-8")
    assert set(DESCRIPTOR.supported_clouds) == {"commercial", "government"}
    assert DESCRIPTOR.allowed_hosts == ALL_HOSTS == ("graph.microsoft.com", "graph.microsoft.us")
    assert CLOUD_HOSTS["government"] == "graph.microsoft.us"
    for cloud in ("Commercial", "US Gov L4"):
        assert cloud in text


@pytest.mark.parametrize("cloud", ["aws", "other"])
async def test_an_unknown_cloud_is_refused_without_a_request(cloud: str) -> None:
    from neurosphere_connector_entra_shadow_ai import EntraShadowAiConnector
    from neurosphere_connector_entra_shadow_ai.hosts import cloud_of

    from .esa_fakes import Recorder, graph

    assert cloud_of(f"{cloud}:x:y:domain:z") is None
    rec = Recorder(graph())
    ctx, _ = context(rec)
    domain = type(ctx.config.domain_ids[0]).model_construct(f"{cloud}:x:y:domain:z")
    ctx = replace(ctx, config=ctx.config.model_copy(update={"domain_ids": [domain]}))
    result = await EntraShadowAiConnector(DESCRIPTOR.conformance_factory().manifest).collect(ctx)
    assert result.reason == "connector_cloud_unsupported"
    assert rec.requests == []


def test_the_shipped_list_cites_a_source_and_date_for_every_entry() -> None:
    known = shipped_known_apps()
    assert known.version == "2026-12-19"
    assert len(known.apps) >= 1
    for app in known.apps:
        assert app.source_url and app.source_url.startswith("https://learn.microsoft.com/")
        assert app.retrieved is not None
        assert app.origin == "shipped"


_ENTRY = (
    "version: 2026-12-19\n"
    "apps:\n"
    "  - key: some-app\n"
    "    name: Some app\n"
    "    category: generative-ai-assistant\n"
    "    app_id: {app_id}\n"
    "{extra}"
)


@pytest.mark.parametrize(
    "extra",
    [
        "",
        "    source_url: https://learn.microsoft.com/x\n",
        "    retrieved: 2026-12-19\n",
        "    source_url: http://learn.microsoft.com/x\n    retrieved: 2026-12-19\n",
        "    source_url: https://learn.microsoft.com/x\n    retrieved: someday\n",
    ],
)
def test_the_loader_rejects_an_entry_without_source_and_date(extra: str) -> None:
    with pytest.raises(KnownAppsError):
        KnownAiApps.from_yaml(_ENTRY.format(app_id=guid("x"), extra=extra))


def test_the_loader_accepts_a_cited_entry_and_rejects_duplicates_and_bad_keys() -> None:
    ok = "    source_url: https://learn.microsoft.com/x\n    retrieved: 2026-12-19\n"
    loaded = KnownAiApps.from_yaml(_ENTRY.format(app_id=guid("x"), extra=ok))
    assert [a.key for a in loaded.apps] == ["some-app"]
    entry = _ENTRY.format(app_id=guid("x"), extra=ok).split("apps:\n", 1)[1]
    doubled = "version: 2026-12-19\napps:\n" + entry + entry
    with pytest.raises(KnownAppsError):
        KnownAiApps.from_yaml(doubled)
    with pytest.raises(KnownAppsError):
        KnownAiApps.from_yaml(
            _ENTRY.format(app_id=guid("x"), extra=ok).replace("some-app", "some_app")
        )
    with pytest.raises(KnownAppsError):
        KnownAiApps.from_yaml(_ENTRY.format(app_id="not-a-guid", extra=ok))


def test_customer_additions_and_exclusions_merge() -> None:
    shipped = shipped_known_apps()
    added = guid("added")
    merged = shipped.merged(f"my-ai={added}", f"{APP.key}")
    keys = [a.key for a in merged.apps]
    assert "my-ai" in keys and APP.key not in keys
    assert merged.by_app_id()[added].origin == "customer"
    by_id = shipped.merged(None, APP.app_id.upper())
    assert APP.key not in [a.key for a in by_id.apps]
    with pytest.raises(KnownAppsError):
        shipped.merged(",".join(f"a{n}={guid(str(n))}" for n in range(21)))


@pytest.mark.parametrize(
    "document",
    [
        {"report_id": "x", "userPrincipalName": "a"},
        {"report_id": "person@example.test"},
        {"connector_id": "https://example.test/x"},
        {"metrics": [{"feature": "not-an-app"}]},
        {"report_id": "esa-" + guid("leak")},
    ],
)
def test_the_output_guard_rejects_person_shaped_outputs(document: dict[str, Any]) -> None:
    with pytest.raises(OutputGuardError):
        assert_aggregate_only(document)


def test_the_output_guard_accepts_an_aggregate() -> None:
    assert_aggregate_only(
        {"report_id": "esa-app-20261218", "metrics": [{"feature": f"app-{APP.app_id}"}]}
    )


async def test_the_connector_passes_the_contract_kit() -> None:
    assert await check_connector_contract(DESCRIPTOR.conformance_factory()) == []


async def test_a_broken_variant_is_rejected_by_the_kit() -> None:
    class NoHealth(NotBuiltConnector):
        health = None  # type: ignore[assignment]

    broken = replace(
        DESCRIPTOR,
        conformance_factory=lambda: NoHealth(DESCRIPTOR.conformance_factory().manifest),
    )
    codes = {v.code for v in await check_connector_contract(broken.conformance_factory())}
    assert "health_missing" in codes


def test_descriptor_settings_and_credentials() -> None:
    assert set(DESCRIPTOR.settings) == {
        "sign_ins_enabled",
        "consent_enabled",
        "min_users_reported",
        "known_apps_add",
        "known_apps_exclude",
    }
    assert DESCRIPTOR.settings["min_users_reported"].min_value == 2
    assert DESCRIPTOR.status == "built"
    assert DESCRIPTOR.emits_events is False
    assert DESCRIPTOR.credential_kinds == ("managed_identity",)


def test_live_check_refuses_without_approval_tenant_operator_and_aggregates_statement(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NS_LIVE_APPROVED", raising=False)
    assert live_check.main([]) == 2
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")
    full = ["--tenant", TENANT, "--operator", "op1", "--aggregates-only", "yes"]
    assert live_check.main(full[2:]) == 2
    assert live_check.main(full[:2] + full[4:]) == 2
    assert live_check.main(full[:4]) == 2
    assert live_check.main(full) == 3
    assert "OPEN" in capsys.readouterr().out
