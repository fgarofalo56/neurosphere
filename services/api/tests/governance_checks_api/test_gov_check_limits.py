"""PRP-129 criterion 5 (body part): 4096-byte cap, unknown properties, media type."""

from __future__ import annotations

import json

import pytest

from .gov_check_support import CI_APP, body, build


def test_declared_oversize_body_is_413() -> None:
    w = build()
    payload = json.dumps({**body(), "pad": "x" * 5000})
    response = w.post(CI_APP, content=payload, headers={"Content-Type": "application/json"})
    assert response.status_code == 413
    assert response.json()["reason"] == "body_too_large"
    assert "xxxx" not in response.text


def test_unknown_property_is_422_and_not_echoed() -> None:
    w = build()
    response = w.post(CI_APP, {**body(), "pre_approved": True})
    assert response.status_code == 422
    assert response.json()["reason"] == "invalid_registration_check_request"
    assert "pre_approved" not in response.text


@pytest.mark.parametrize(
    "payload",
    [
        {**body(), "agent_version_id": None},
        {**body(), "customer_id": "fabrikam"},
        {**body(), "pipeline": {"provider": "github_actions", "run_ref": "bad ref!"}},
        {**body(), "agent_version_id": "https://example.invalid/x"},
    ],
)
def test_invalid_bodies_are_422(payload: dict) -> None:
    w = build()
    response = w.post(CI_APP, payload)
    assert response.status_code == 422


def test_not_json_is_422() -> None:
    w = build()
    response = w.post(CI_APP, content=b"x=1", headers={"Content-Type": "text/plain"})
    assert response.status_code == 422
    assert response.json()["reason"] == "unsupported_media_type"


def test_malformed_json_is_422() -> None:
    w = build()
    response = w.post(CI_APP, content=b"{", headers={"Content-Type": "application/json"})
    assert response.status_code == 422
