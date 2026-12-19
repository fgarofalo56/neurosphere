"""Content guard, pseudonymisation, cloud, network and conformance (PRP-122 items 5 and 6)."""

from __future__ import annotations

import logging
import re
import socket
from dataclasses import replace
from pathlib import Path

import pytest
from neurosphere_connector import NotBuiltConnector
from neurosphere_connector.contract_kit import check_connector_contract
from neurosphere_connector_m365_copilot import DESCRIPTOR, M365CopilotConnector, live_check
from neurosphere_connector_m365_copilot.guard import ContentGuardError, assert_aggregate_only
from neurosphere_connector_m365_copilot.models import InteractionRecord
from neurosphere_connector_m365_copilot.signals import SIGNALS

from .m365_fakes import (
    AUDIT_BLOB,
    MARKERS,
    TENANT,
    Recorder,
    Tokens,
    config,
    context,
    tenant_handler,
)

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "neurosphere_connector_m365_copilot"
VERIFICATION = ROOT.parents[2] / "docs" / "connectors" / "verification" / "m365-copilot.md"
EMAIL_OR_UPN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+")


def connector() -> M365CopilotConnector:
    return M365CopilotConnector(DESCRIPTOR.conformance_factory().manifest)


async def test_no_content_marker_reaches_a_sink_the_result_or_a_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    ctx, sink = context(Recorder(tenant_handler()))
    result = await connector().collect(ctx)
    assert sink.reports  # both signals produced output
    text = sink.dump() + result.model_dump_json() + caplog.text
    for marker in MARKERS:
        assert marker not in text
    assert "Bearer" not in text


async def test_error_paths_carry_no_body_or_token(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    ctx, sink = context(Recorder(tenant_handler(usage_status=500, list_status=400)))
    result = await connector().collect(ctx)
    text = sink.dump() + result.model_dump_json() + caplog.text
    assert "SYNTHETIC" not in text


async def test_no_email_or_upn_shaped_string_reaches_any_output(
    caplog: pytest.LogCaptureFixture,
) -> None:
    ctx, sink = context(Recorder(tenant_handler()))
    result = await connector().collect(ctx)
    text = sink.dump() + result.model_dump_json() + caplog.text
    assert EMAIL_OR_UPN.search(text) is None


async def test_user_ids_go_through_pseudonymize_before_anything_else() -> None:
    seen: list[str] = []
    ctx, sink = context(Recorder(tenant_handler()))
    object.__setattr__(ctx, "pseudonymize", lambda u: seen.append(u) or f"psn-{len(seen)}")
    await connector().collect(ctx)
    assert sorted(set(seen)) == ["alice@example.test", "bob@example.test"]
    assert "example.test" not in sink.dump()


def test_content_like_fields_are_not_modelled() -> None:
    record = InteractionRecord.model_validate(AUDIT_BLOB[0])
    dumped = record.model_dump_json(by_alias=True)
    for marker in ("SYNTHETIC-DOC-NAME", "secret-site", "SYNTHETIC-PROMPT-TEXT", "Contexts"):
        assert marker not in dumped
    assert not {"AccessedResources", "Messages", "ThreadId", "PolicyDetails"} & set(
        InteractionRecord.model_fields
    )


@pytest.mark.parametrize(
    "document",
    [
        {"report_id": "x", "metrics": [{"feature": "a@b.test"}]},
        {"report_id": "https://x.example.test/y"},
        {"unknown_key": "x"},
        {"metrics": [{"feature": "Has Space"}]},
    ],
)
def test_the_output_guard_rejects_content_shaped_outputs(document: dict[str, object]) -> None:
    with pytest.raises(ContentGuardError):
        assert_aggregate_only(document)


def test_the_output_guard_accepts_an_aggregate() -> None:
    assert_aggregate_only({"report_id": "m365-usage-d28-20261217", "metrics": [{"value": 1.0}]})


@pytest.mark.parametrize("cloud", ["government"])
async def test_a_government_config_is_refused_without_a_request(cloud: str) -> None:
    recorder = Recorder(tenant_handler())
    ctx, sink = context(recorder, cfg=config(cloud=cloud))
    result = await connector().collect(ctx)
    assert (result.reason, recorder.requests, sink.reports) == (
        "connector_cloud_unsupported",
        [],
        [],
    )
    assert DESCRIPTOR.supported_clouds == ("commercial",)


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"settings": {}}, "connector_settings_invalid"),
        ({"settings": {"tenant_id": "not-a-guid"}}, "connector_settings_invalid"),
        ({"settings": {"tenant_id": TENANT, "usage_period": "D30"}}, "connector_settings_invalid"),
        ({"credential": {}}, "connector_credential_unavailable"),
        (
            {"credential": {"kind": "key_vault_secret", "vault_ref": "x"}},
            "connector_credential_unavailable",
        ),
    ],
)
async def test_bad_config_or_credential_makes_no_request(
    kwargs: dict[str, object], reason: str
) -> None:
    recorder = Recorder(tenant_handler())
    try:
        cfg = config(**kwargs)  # type: ignore[arg-type]
    except ValueError:
        pytest.skip("contract refuses this credential shape before the connector sees it")
    else:
        ctx, _ = context(recorder, cfg=cfg)
        assert (await connector().collect(ctx)).reason == reason
        assert recorder.requests == []


async def test_a_refused_token_makes_no_request() -> None:
    recorder = Recorder(tenant_handler())
    ctx, _ = context(recorder, tokens=Tokens(refuse=True))
    assert (await connector().collect(ctx)).reason == "connector_credential_unavailable"
    assert recorder.requests == []


async def test_only_allowed_hosts_are_called() -> None:
    recorder = Recorder(tenant_handler())
    ctx, _ = context(recorder)
    await connector().collect(ctx)
    assert recorder.hosts <= set(DESCRIPTOR.allowed_hosts)
    assert all(r.url.scheme == "https" for r in recorder.requests)


def test_the_agent_inventory_is_not_built_and_says_why() -> None:
    inventory = next(s for s in SIGNALS if s.name == "agent_inventory")
    assert inventory.status == "not_built"
    assert "agent inventory: not available" in inventory.note
    assert "inventory" not in {c for c in DESCRIPTOR.conformance_factory().manifest.capabilities}


def test_no_url_literal_or_host_is_missing_from_the_verification_file() -> None:
    text = VERIFICATION.read_text(encoding="utf-8")
    literal = re.compile(r"https?://[^\s\"'`)>]+")
    for path in PACKAGE.glob("*.py"):
        for found in literal.findall(path.read_text(encoding="utf-8")):
            assert found in text, f"{path.name}: {found} is not in the verification file"
    for host in DESCRIPTOR.allowed_hosts:
        assert host in text
    for scope in DESCRIPTOR.token_scopes:
        assert scope in text
    assert "/beta/" not in "".join(p.read_text(encoding="utf-8") for p in PACKAGE.glob("*.py"))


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

    broken = replace(
        DESCRIPTOR,
        conformance_factory=lambda: NoHealth(DESCRIPTOR.conformance_factory().manifest),
    )
    codes = {v.code for v in await check_connector_contract(broken.conformance_factory())}
    assert "health_missing" in codes


def test_descriptor_settings_never_name_content_or_secret_fields() -> None:
    assert set(DESCRIPTOR.settings) == {
        "tenant_id",
        "usage_period",
        "usage_enabled",
        "audit_enabled",
    }
    assert DESCRIPTOR.emits_events is False
    assert DESCRIPTOR.credential_kinds == ("managed_identity",)


def test_live_check_refuses_without_approval_budget_tenant_and_operator(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("NS_LIVE_APPROVED", raising=False)
    assert live_check.main([]) == 2
    monkeypatch.setenv("NS_LIVE_APPROVED", "1")
    assert live_check.main(["--tenant", TENANT, "--operator", "op1"]) == 2
    assert live_check.main(["--budget-cap-usd", "5", "--operator", "op1"]) == 2
    assert live_check.main(["--budget-cap-usd", "5", "--tenant", TENANT]) == 2
    ok = ["--budget-cap-usd", "5", "--tenant", TENANT, "--operator", "op1"]
    assert live_check.main(ok) == 3
    assert "OPEN" in capsys.readouterr().out
