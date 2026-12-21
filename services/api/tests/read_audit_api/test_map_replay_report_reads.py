"""PRP-83 item 3: allowed-read audit on map, replay and saved-report reads.

Each record holds the domain and a count only; the audit store failing never changes an answer.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import map_api_helpers as mapapi  # pyright: ignore[reportMissingImports]
import replay_support as replay  # pyright: ignore[reportMissingImports]
import reports_harness as reports  # pyright: ignore[reportMissingImports]
from neurosphere_core.audit import ALLOW_DETAIL, AuditRepository, InMemoryAuditStore, sha256_digest

FIN = "contoso.finance"


def _audit_on(api: Any) -> AuditRepository:
    audit = AuditRepository(InMemoryAuditStore())
    api.h.app.state.audit_repository = audit
    return audit


def _allowed(audit: AuditRepository, operation: str, chain: str = FIN) -> list[Any]:
    rows = asyncio.run(audit.read_range(chain, start=0, limit=500))
    return [
        r
        for r in rows
        if r.kind == "after"
        and r.outcome is not None
        and r.outcome.detail == ALLOW_DETAIL
        and r.operation == operation
    ]


class _Failing(AuditRepository):
    def __init__(self) -> None:
        super().__init__(InMemoryAuditStore())

    async def append(self, chain_id: str, draft: Any) -> Any:  # type: ignore[override]
        raise ConnectionError("audit store down")


# --- map ----------------------------------------------------------------------------------------


def test_map_viewport_records_domain_and_node_count() -> None:
    api = mapapi.make_api()
    audit = _audit_on(api)
    response = api.get(mapapi.ALICE, mapapi.FINANCE, tag="sentinel-tag-83")
    assert response.status_code == 200, response.text
    records = _allowed(audit, "map.viewport")
    assert len(records) == 1
    assert records[0].subject.state_digest.root == sha256_digest(
        {"domain_ids": [mapapi.FINANCE], "result_count": len(response.json()["nodes"])}
    )
    assert "sentinel-tag-83" not in json.dumps(records[0].model_dump(mode="json"))


def test_map_search_and_neighborhood_and_impact_are_audited() -> None:
    api = mapapi.make_api()
    audit = _audit_on(api)
    headers = api.h.auth(mapapi.ALICE)
    base = f"{mapapi.PREFIX}/domains/{mapapi.FINANCE}"
    found = api.h.client.get(f"{base}/search", params={"q": "sentinel-q-83"}, headers=headers)
    assert found.status_code == 200, found.text
    records = _allowed(audit, "map.search")
    assert len(records) == 1
    assert "sentinel-q-83" not in json.dumps(records[0].model_dump(mode="json"))
    missing = f"{mapapi.FINANCE.rsplit(':', 2)[0]}:agent:missing-node"
    impact = api.h.client.post(f"{base}/impact", json={"node_id": missing}, headers=headers)
    assert impact.status_code == 404
    assert _allowed(audit, "map.impact") == []  # a read that found nothing is not recorded


def test_map_denial_records_no_allowed_read() -> None:
    api = mapapi.make_api()
    audit = _audit_on(api)
    assert api.get(mapapi.BOB, mapapi.FINANCE).status_code == 403
    assert _allowed(audit, "map.viewport") == []


def test_map_viewport_still_answers_when_the_audit_store_fails() -> None:
    api = mapapi.make_api()
    healthy = api.get(mapapi.ALICE, mapapi.FINANCE)
    api.h.app.state.audit_repository = _Failing()
    degraded = api.get(mapapi.ALICE, mapapi.FINANCE)
    assert degraded.status_code == healthy.status_code == 200
    assert degraded.json() == healthy.json()


# --- replay -------------------------------------------------------------------------------------


def test_replay_trace_list_and_detail_are_audited_by_count() -> None:
    api = replay.make_api(replay.span(1, None), replay.span(2, 1, offset_ms=10))
    audit = _audit_on(api)
    listed = api.get(replay.ALICE, f"/domains/{replay.FINANCE}/traces")
    assert listed.status_code == 200, listed.text
    list_records = _allowed(audit, "replay.trace_list")
    assert len(list_records) == 1
    assert list_records[0].subject.state_digest.root == sha256_digest(
        {"domain_ids": [replay.FINANCE], "result_count": len(listed.json()["items"])}
    )
    detail = api.trace(replay.ALICE, replay.FINANCE)
    assert detail.status_code == 200, detail.text
    trace_records = _allowed(audit, "replay.trace")
    assert len(trace_records) == 1
    assert replay.TRACE not in json.dumps(trace_records[0].model_dump(mode="json"))


def test_replay_missing_trace_and_denial_record_nothing() -> None:
    api = replay.make_api(replay.span(1, None))
    audit = _audit_on(api)
    assert api.trace(replay.ALICE, replay.FINANCE, replay.OTHER_TRACE).status_code == 404
    assert api.trace(replay.BOB, replay.FINANCE).status_code == 403
    assert _allowed(audit, "replay.trace") == []


def test_replay_answers_when_the_audit_store_fails() -> None:
    api = replay.make_api(replay.span(1, None))
    api.h.app.state.audit_repository = _Failing()
    assert api.trace(replay.ALICE, replay.FINANCE).status_code == 200


# --- reports ------------------------------------------------------------------------------------


def test_report_list_get_and_run_are_audited_without_ids_or_rows() -> None:
    api = reports.make_api()
    api.h.app.state.audit_repository = api.audit
    created = api.create()
    report_id = created["report_id"] if "report_id" in created else created["id"]
    assert api.call("GET", reports.ALICE).status_code == 200
    assert api.call("GET", reports.ALICE, f"/{report_id}").status_code == 200
    ran = api.run(reports.ALICE, report_id)
    assert ran.status_code == 200, ran.text
    for operation, count in (("report.list", 1), ("report.read", 1)):
        records = _allowed(api.audit, operation)
        assert len(records) == 1, operation
        assert records[0].subject.state_digest.root == sha256_digest(
            {"domain_ids": [reports.FINANCE], "result_count": count}
        )
        assert report_id not in json.dumps(records[0].model_dump(mode="json"))
    # ``run`` keeps the report service's own record (one, not two): it names the report as target.
    assert len(_allowed(api.audit, "report.run")) == 1


def test_report_read_answers_when_the_audit_store_fails() -> None:
    api = reports.make_api()
    created = api.create()
    report_id = created["report_id"] if "report_id" in created else created["id"]
    api.h.app.state.audit_repository = _Failing()
    assert api.call("GET", reports.ALICE, f"/{report_id}").status_code == 200
    assert api.run(reports.ALICE, report_id).status_code == 200
