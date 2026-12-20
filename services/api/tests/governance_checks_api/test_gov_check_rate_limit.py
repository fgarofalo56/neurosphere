"""PRP-129 criterion 5 (rate part): 429 with Retry-After before any store read, keyed by the
derived principal, never a header."""

from __future__ import annotations

from typing import Any

from neurosphere_api.governance.checks import GovCheckRateLimiter

from .gov_check_support import CI_APP, CI_APP_2, build


class _CountingCatalog:
    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.reads = 0

    async def get(self, scope: Any, entity_id: str) -> Any:
        self.reads += 1
        return await self.inner.get(scope, entity_id)

    async def versions_of(self, *args: Any) -> Any:
        self.reads += 1
        return await self.inner.versions_of(*args)


def test_burst_then_429_with_retry_after_and_no_store_read() -> None:
    w = build(rate=60, burst=2)
    counting = _CountingCatalog(w.plane.checker._catalog)  # type: ignore[attr-defined]
    w.plane.checker._catalog = counting  # type: ignore[attr-defined]
    assert w.post(CI_APP).status_code == 200
    assert w.post(CI_APP).status_code == 200
    reads = counting.reads
    limited = w.post(CI_APP)
    assert limited.status_code == 429
    assert limited.json()["reason"] == "rate_limited"
    assert int(limited.headers["retry-after"]) >= 1
    assert "Producer" not in limited.text
    assert counting.reads == reads  # refused before the catalog was read
    denied = [
        r
        for r in w.records("contoso.read-audit")
        if r.operation == "governance.registration_check" and r.kind == "denied"
    ]
    assert len(denied) == 1 and denied[0].denial.code == "rate_limited"


def test_the_bucket_refills() -> None:
    w = build(rate=60, burst=1)
    assert w.post(CI_APP).status_code == 200
    assert w.post(CI_APP).status_code == 429
    w.world.h.clock.advance(1.5)
    assert w.post(CI_APP).status_code == 200


def test_the_key_is_the_principal_not_a_header() -> None:
    w = build(rate=60, burst=1)
    assert w.post(CI_APP).status_code == 200
    spoofed = w.post(CI_APP, headers={"X-Forwarded-For": "10.0.0.9", "X-Principal": "other"})
    assert spoofed.status_code == 429
    assert w.post(CI_APP_2).status_code == 200


def test_limiter_refuses_nonsense_settings() -> None:
    import pytest

    with pytest.raises(ValueError):
        GovCheckRateLimiter(0, 1)
    with pytest.raises(ValueError):
        GovCheckRateLimiter(1, 0)
