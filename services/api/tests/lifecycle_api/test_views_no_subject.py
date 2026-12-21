"""PRP-83 item 2: views and stored audit records never carry a subject id."""

import hashlib
import uuid

from lifecycle_harness import ADMIN, Env  # pyright: ignore[reportMissingImports]


def _digest(subject: str) -> str:
    return hashlib.sha256(subject.encode()).hexdigest()[:12]


async def test_requests_list_and_audit_hold_only_the_digest(env: Env) -> None:
    subject = "subject-" + uuid.uuid4().hex
    erase = env.call(
        ADMIN, "POST", "/requests", json={"action": "erase_subject", "subject_id": subject}
    )
    assert erase.status_code == 202
    hold = env.call(
        ADMIN, "POST", "/holds", json={"reason_code": "litigation", "subject_id": subject}
    )
    assert hold.status_code == 201
    target = env.call(
        ADMIN,
        "POST",
        "/requests",
        json={
            "action": "delete",
            "target": {
                "target_kind": "interaction",
                "container": "interactions",
                "record_id": "rec-77",
            },
        },
    )
    assert target.status_code == 202

    listed = env.call(ADMIN, "GET", "/requests")
    one = env.call(ADMIN, "GET", f"/requests/{erase.json()['request_id']}")
    holds = env.call(ADMIN, "GET", "/holds")
    for response in (listed, one, holds, hold):
        assert subject not in response.text
    by_action = {r["action"]: r for r in listed.json()}
    assert by_action["erase_subject"]["subject_ref"] == _digest(subject)
    assert len(by_action["erase_subject"]["subject_ref"]) == 12
    assert by_action["delete"]["subject_ref"] is None
    assert by_action["delete"]["target_summary"] == "interaction in interactions"
    assert "rec-77" not in listed.text  # no record id either
    assert holds.json()[0]["subject_ref"] == _digest(subject)
    assert "subject_id" not in holds.json()[0]

    # The stored audit records (read back from the store, not the responses) carry no id.
    rows = await env.audit_rows()
    assert rows, "the writes were audited"
    dump = "".join(r.model_dump_json() for r in rows)
    assert subject not in dump
