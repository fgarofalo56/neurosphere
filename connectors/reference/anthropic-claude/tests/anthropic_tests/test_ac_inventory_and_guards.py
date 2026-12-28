"""Inventory, key material, content guard, hosts, verification tie-in, live check and conformance
(PRP-125 items 2, 3, 4 and 6)."""

from __future__ import annotations

import logging
import re
import socket
from dataclasses import replace
from pathlib import Path

import pytest
from neurosphere_connector import NotBuiltConnector
from neurosphere_connector.contract_kit import check_connector_contract
from neurosphere_connector_anthropic_claude import DESCRIPTOR, live_check
from neurosphere_connector_anthropic_claude.connector import AnthropicClaudeConnector
from neurosphere_connector_anthropic_claude.guard import (
    ContentGuardError,
    assert_aggregate_only,
    assert_inventory_safe,
)
from neurosphere_connector_anthropic_claude.hosts import url
from neurosphere_connector_anthropic_claude.inventory import natural_key
from neurosphere_connector_anthropic_claude.models import Activity, ApiKey, ClaudeCodeRecord
from neurosphere_connector_anthropic_claude.signals import SIGNALS

from .ac_fakes import (
    EMAIL,
    FULL_KEY,
    KEY_HINT,
    Recorder,
    Vendor,
    activity,
    api_key,
    code_record,
    config,
    context,
)

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "neurosphere_connector_anthropic_claude"
VERIFICATION = ROOT.parents[2] / "docs" / "connectors" / "verification" / "anthropic-claude.md"


def _connector() -> AnthropicClaudeConnector:
    connector = DESCRIPTOR.conformance_factory()
    assert isinstance(connector, AnthropicClaudeConnector)
    return connector


async def test_workspaces_and_keys_become_observed_drafts_with_metadata_only() -> None:
    ctx, _, inventory = context(Recorder(Vendor()))
    await _connector().collect(ctx)
    services = [e for e in inventory.created if e[0] == "service"]
    keys = [e for e in inventory.created if e[0] == "workload_identity"]
    assert len(services) == 2 and len(keys) == 2
    _, natural, attrs = keys[0]
    assert re.fullmatch(r"[a-z0-9._/=-]{1,200}", natural)
    assert attrs["vendor_id"] == "apikey_01SyntheticKey01"
    assert attrs["identity_kind"] == "other" and attrs["discovery"] == "discovered"
    assert attrs["status"] == "active" and attrs["scope_type"] == "workspace"
    assert attrs["created_by_ref"].startswith("commercial:acme:anthropic_claude:person:psn_")
    assert attrs["principal_ref"] == attrs["created_by_ref"]
    assert "last_used_at" not in attrs  # not documented
    _, _, ws = services[0]
    assert ws["service_kind"] == "saas" and ws["workspace_geo"] == "us"
    assert "tags" not in ws


async def test_no_key_value_or_hint_appears_in_output_logs_or_status(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    leaky = api_key(3, name=FULL_KEY)
    ctx, usage, inventory = context(Recorder(Vendor(keys=[api_key(1), leaky])))
    result = await _connector().collect(ctx)
    text = inventory.dump() + usage.dump() + caplog.text + repr(result)
    assert FULL_KEY not in text
    assert KEY_HINT not in text
    assert re.search(r"sk-ant", text) is None
    names = {a["display_name"] for _, _, a in inventory.created}
    assert "API key apikey_01SyntheticKey03" in names  # a key-shaped name is replaced
    assert not {"partial_key_hint", "key"} & set(ApiKey.model_fields)


async def test_a_truncated_list_creates_nothing() -> None:
    vendor = Vendor(keys=[api_key(n) for n in range(25)], page_size=1)
    ctx, _, inventory = context(Recorder(vendor))
    result = await _connector().collect(ctx)
    assert inventory.created == []
    assert result.reason == "inventory_truncated"


def test_natural_keys_are_lowercase_and_distinct_for_ids_differing_only_in_case() -> None:
    a, b = natural_key("apikey_01AbC"), natural_key("apikey_01abc")
    assert a != b and a == a.lower()


def test_person_and_content_fields_are_not_modelled() -> None:
    record = ClaudeCodeRecord.model_validate(code_record("2026-12-12"))
    feed = Activity.model_validate(activity(1, "2026-12-12"))
    dumped = record.model_dump_json() + repr(record) + feed.model_dump_json() + repr(feed)
    for marker in (EMAIL, "SYNTHETIC", "192.0.2.34", "user_SYNTHETICUSER01", "file_path"):
        assert marker not in dumped
    assert not {"terminal_type", "organization_id", "prompt"} & set(ClaudeCodeRecord.model_fields)
    assert not {"filename", "claude_chat_id", "message", "organization_id"} & set(
        Activity.model_fields
    )


@pytest.mark.parametrize(
    "document",
    [
        {"report_id": "x", "metrics": [{"feature": "a@b.test"}]},
        {"report_id": "https://x.example.test/y"},
        {"unknown_key": "x"},
        {"metrics": [{"feature": "Has Space"}]},
        {"report_id": "sk" + "-ant-" + "abc"},
    ],
)
def test_the_output_guard_rejects_content_shaped_outputs(document: dict[str, object]) -> None:
    with pytest.raises(ContentGuardError):
        assert_aggregate_only(document)


@pytest.mark.parametrize(
    "attributes",
    [{"name": EMAIL}, {"Bad": 1}, {"nested": {"a": 1}}, {"hint": KEY_HINT}, {"long": "a" * 300}],
)
def test_the_inventory_guard_rejects_unsafe_attributes(attributes: dict[str, object]) -> None:
    with pytest.raises(ContentGuardError):
        assert_inventory_safe(attributes)


def test_only_allow_listed_read_paths_build_urls() -> None:
    with pytest.raises(ValueError, match="allow-listed"):
        url("/v1/compliance/apps/chats")
    assert url("/v1/organizations/analytics/usage").startswith("https://")


def test_signals_say_what_is_not_built_and_why() -> None:
    status = {s.name: s.status for s in SIGNALS}
    assert status["enterprise_claude_code_usage"] == "not_built"
    assert status["audit_events"] == "not_built"
    assert status["conversation_content"] == "not_built"
    manifest = DESCRIPTOR.conformance_factory().manifest
    assert "audit_events" not in manifest.capabilities
    assert {"usage_reports", "catalog_discovery"} <= set(manifest.capabilities)
    assert DESCRIPTOR.emits_events is False


def test_clouds_hosts_and_credentials_come_from_the_verification_file() -> None:
    text = VERIFICATION.read_text(encoding="utf-8")
    assert DESCRIPTOR.supported_clouds == ("commercial",)
    assert DESCRIPTOR.allowed_hosts == ("api.anthropic.com",)
    assert DESCRIPTOR.token_scopes == ()
    for host in DESCRIPTOR.allowed_hosts:
        assert re.search(re.escape(host), text) is not None
    for needle in ("read:compliance_activities", "read:analytics", "Admin API key", "Government"):
        assert needle in text


def test_no_url_or_path_literal_is_missing_from_the_verification_file() -> None:
    text = VERIFICATION.read_text(encoding="utf-8")
    literal = re.compile(r"https?://[^\s\"'`)>]+|\"(/v1/[^\"]+)\"")
    for path in PACKAGE.glob("*.py"):
        for match in literal.finditer(path.read_text(encoding="utf-8")):
            found = match.group(1) or match.group(0)
            assert found in text, f"{path.name}: {found} is not in the verification file"


def test_no_write_verb_or_content_endpoint_exists_in_the_package() -> None:
    source = "".join(p.read_text(encoding="utf-8") for p in PACKAGE.glob("*.py"))
    for forbidden in ('"POST"', '"DELETE"', '"PATCH"', '"PUT"', "/chats", "/files", "/projects"):
        assert forbidden not in source, forbidden


def test_descriptor_settings_never_name_content_or_secret_fields() -> None:
    assert set(DESCRIPTOR.settings) == {
        "usage_enabled",
        "cost_enabled",
        "inventory_enabled",
        "claude_code_enabled",
        "compliance_enabled",
    }
    assert all(spec.type == "boolean" for spec in DESCRIPTOR.settings.values())
    assert DESCRIPTOR.credential_kinds == ("key_vault_secret",)
    assert DESCRIPTOR.status == "built"


async def test_compliance_is_off_by_default() -> None:
    recorder = Recorder(Vendor())
    ctx, _, _ = context(recorder, cfg=config())
    await _connector().collect(ctx)
    assert all(r.url.path != "/v1/compliance/activities" for r in recorder.requests)


def test_no_real_socket_is_opened_by_these_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: object, **_k: object) -> None:
        raise AssertionError("no socket")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    assert DESCRIPTOR.conformance_factory().manifest.supported_clouds


async def test_the_connector_passes_the_contract_kit() -> None:
    assert await check_connector_contract(DESCRIPTOR.conformance_factory()) == []


async def test_a_broken_variant_is_rejected_by_the_kit() -> None:
    class NoHealth(NotBuiltConnector):
        health = None  # type: ignore[assignment]

    manifest = DESCRIPTOR.conformance_factory().manifest
    broken = replace(DESCRIPTOR, conformance_factory=lambda: NoHealth(manifest))
    codes = {v.code for v in await check_connector_contract(broken.conformance_factory())}
    assert "health_missing" in codes


def test_live_check_refuses_without_approval_budget_organization_and_operator(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NS_LIVE_APPROVED", raising=False)
    assert live_check.main([]) == 2
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")
    assert live_check.main(["--organization", "synthetic-org", "--operator", "op1"]) == 2
    assert live_check.main(["--budget-cap-usd", "5", "--operator", "op1"]) == 2
    assert live_check.main(["--budget-cap-usd", "5", "--organization", "synthetic-org"]) == 2
    ok = ["--budget-cap-usd", "5", "--organization", "synthetic-org", "--operator", "op1"]
    assert live_check.main(ok) == 3
    assert "OPEN" in capsys.readouterr().out


async def test_a_persons_key_shows_the_key_id_and_a_service_key_keeps_its_name() -> None:
    mine = api_key(1, name="jane-laptop")
    shared = api_key(2, name="build-pipeline")
    shared["principal"] = {"type": "service_account_actor", "service_account_id": "svac_01Syn"}
    ctx, _, inventory = context(Recorder(Vendor(keys=[mine, shared])))
    await _connector().collect(ctx)
    names = {a["display_name"] for k, _, a in inventory.created if k == "workload_identity"}
    assert names == {"API key apikey_01SyntheticKey01", "build-pipeline"}


async def test_a_key_with_no_known_owner_shows_the_key_id() -> None:
    orphan = api_key(1, name="jane-laptop")
    orphan["principal"] = orphan["created_by"] = None
    ctx, _, inventory = context(Recorder(Vendor(keys=[orphan])))
    await _connector().collect(ctx)
    names = [a["display_name"] for k, _, a in inventory.created if k == "workload_identity"]
    assert names == ["API key apikey_01SyntheticKey01"]
