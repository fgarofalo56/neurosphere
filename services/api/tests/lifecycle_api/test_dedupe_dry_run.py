"""PRP-83 item 2: a real request and a dry-run of the same target are different jobs."""

from typing import Any

from lifecycle_harness import ADMIN, VIEWER, Env  # pyright: ignore[reportMissingImports]

BODY: dict[str, Any] = {
    "action": "delete",
    "target": {"target_kind": "catalog", "container": "catalog", "record_id": "doc-1"},
}


def _submit(env: Env, **extra: Any) -> dict[str, Any]:
    resp = env.call(ADMIN, "POST", "/requests", json={**BODY, **extra})
    assert resp.status_code == 202, resp.text
    return resp.json()


def test_real_request_after_a_pending_dry_run_is_its_own_job(env: Env) -> None:
    dry = _submit(env, dry_run=True)
    real = _submit(env)
    assert real["deduplicated"] is False
    assert real["request_id"] != dry["request_id"]
    stored = env.call(ADMIN, "GET", f"/requests/{real['request_id']}").json()
    assert stored["dry_run"] is False


def test_dry_run_after_a_pending_real_request_is_its_own_job(env: Env) -> None:
    real = _submit(env)
    dry = _submit(env, dry_run=True)
    assert dry["deduplicated"] is False and dry["request_id"] != real["request_id"]


def test_identical_real_requests_still_deduplicate(env: Env) -> None:
    first = _submit(env)
    second = _submit(env)
    assert second["deduplicated"] is True and second["request_id"] == first["request_id"]
    assert len(env.call(ADMIN, "GET", "/requests").json()) == 1


def test_authorization_is_checked_before_the_body_is(env: Env) -> None:
    # An unauthorised caller with an invalid body gets 403, not 422.
    assert env.call(VIEWER, "POST", "/requests", json={"action": "bogus"}).status_code == 403
    assert env.call(VIEWER, "POST", "/holds", json={"reason_code": "x"}).status_code == 403
