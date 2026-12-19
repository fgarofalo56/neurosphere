"""Execution path of ``lineage_push`` (PRP-121 item 7): permission rechecked before apply, audit
before and after with ids only, nothing written without a registered connector, a failed write
restored, no vendor text or token in audit or intent views, and the Government boundary."""

from __future__ import annotations

import pytest
from neurosphere_connector.write import WriteRequest, WriteTargetRegistry
from neurosphere_connector_unity_catalog.lineage_push import UnityLineagePushConnector
from neurosphere_core.errors import CapabilityUnavailableError
from neurosphere_workers.actions.lineage_push import (
    LineagePushSettings,
    build_lineage_push_targets,
)

from .lp_security_support import (
    CUSTOMER,
    DOMAIN,
    HOST,
    MAKER_ID,
    TOKEN_TEXT,
    VENDOR_BODY,
    Plane,
    RecordingUnity,
    draft_request,
    export,
)


async def test_permission_is_rechecked_before_apply() -> None:
    plane, unity = Plane(), RecordingUnity()
    key = await plane.approved()
    plane.rechecker.revoke(MAKER_ID, CUSTOMER, DOMAIN, "action.execute")
    report = await plane.executor(unity).execute(key)
    assert report.outcome != "succeeded"
    assert unity.writes == []


async def test_audit_before_and_after_with_ids_only() -> None:
    plane, unity = Plane(), RecordingUnity()
    key = await plane.approved()
    report = await plane.executor(unity).execute(key)
    assert report.outcome == "succeeded"
    phases = [(e.kind, e.phase) for e in plane.auditor.events if e.operation == "action.execute"]
    assert ("before", "applying") in phases and ("after", "applied") in phases
    text = plane.audit_text()
    assert "main.sales.orders" not in text  # external references stay in the diff only
    assert HOST not in text


async def test_without_a_registered_connector_nothing_is_written() -> None:
    plane, unity = Plane(), RecordingUnity()
    key = await plane.approved()
    report = await plane.executor(None).execute(key)
    assert report.outcome != "succeeded"
    assert unity.writes == []


async def test_a_failed_write_is_restored_and_leaks_nothing() -> None:
    plane, unity = Plane(), RecordingUnity(fail=True)
    key = await plane.approved()
    report = await plane.executor(unity).execute(key)
    assert report.outcome != "succeeded"
    assert unity.objects == set() and unity.relationships == set()
    stored = await plane.service.get(key)
    views = plane.audit_text() + stored.model_dump_json() + repr(report)
    assert VENDOR_BODY not in views
    assert TOKEN_TEXT not in views


async def test_government_never_registers_and_a_commercial_connector_refuses_it() -> None:
    registry = WriteTargetRegistry()
    on = LineagePushSettings(enabled=True, unity_workspace_host=HOST)
    unity = RecordingUnity()
    assert (
        build_lineage_push_targets(registry, cloud="government", settings=on, unity_api=unity) == ()
    )
    with pytest.raises(ValueError):
        UnityLineagePushConnector(unity, cloud="government")
    gov = draft_request(export(cloud="government"))

    request = WriteRequest(
        target=gov.target, target_version=gov.target_version, proposed_diff=gov.proposed_diff
    )
    with pytest.raises(CapabilityUnavailableError):
        await UnityLineagePushConnector(unity).dry_run(request)
    assert unity.calls == []
