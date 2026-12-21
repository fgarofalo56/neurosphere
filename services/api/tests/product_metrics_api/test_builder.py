"""The ``product_metrics`` runtime builder (PRP-134 item 5): settings, status, installed pieces."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_api.metrics.product import STATE_ATTRIBUTE, ProductMetricsPlane
from neurosphere_api.runtime.builders import default_builders
from neurosphere_api.runtime.builders import product_metrics as builder
from neurosphere_api.runtime.status import OPTIONAL_COMPONENTS
from neurosphere_core.cloud import CloudName, Settings
from neurosphere_core.product_metrics import InMemoryUsageStore, StoreUsageSink
from runtime_api.runtime_helpers import compose  # pyright: ignore[reportMissingImports]


def _compose(monkeypatch: pytest.MonkeyPatch, env: str = "local", **v: str) -> Any:
    for name, value in v.items():
        monkeypatch.setenv(name, value)
    return compose(
        None,
        builders=(builder.BUILDER,),
        settings=Settings(env=env, cloud=CloudName.COMMERCIAL),  # type: ignore[arg-type]
    )


def _plane(composed: Any) -> ProductMetricsPlane:
    plane = getattr(composed.app.state, STATE_ATTRIBUTE)
    assert isinstance(plane, ProductMetricsPlane)
    return plane


def test_builder_is_optional_and_runs_before_admin() -> None:
    names = [spec.name for spec in default_builders()]
    assert names.index("product_metrics") < names.index("admin")
    assert builder.BUILDER.components == ("product_metrics",)
    assert "product_metrics" in OPTIONAL_COMPONENTS


def test_local_memory_backend_installs_the_sink_and_the_plane(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed = _compose(monkeypatch, NS_METRICS_BACKEND="memory")
    assert composed.registry.get("product_metrics").state == "ok"
    assert isinstance(composed.app.state.copilot_usage_sink, StoreUsageSink)
    plane = _plane(composed)
    assert isinstance(plane.usage, InMemoryUsageStore) and plane.reason is None
    assert plane.data_origin == "synthetic"  # NS_ENV=local runs the synthetic sandbox


def test_usage_off_disables_without_blocking_readiness(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, NS_METRICS_USAGE_ENABLED="false")
    status = composed.registry.get("product_metrics")
    assert status.state == "disabled" and not status.blocks_readiness
    assert composed.app.state.copilot_usage_sink is None
    plane = _plane(composed)
    assert plane.usage is None and plane.reason == "usage_disabled"


def test_memory_outside_local_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, env="dev", NS_METRICS_BACKEND="memory")
    status = composed.registry.get("product_metrics")
    assert status.state == "failed" and status.reason == "product_metrics_memory_not_local"
    assert composed.app.state.copilot_usage_sink is None


def test_invalid_settings_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    composed = _compose(monkeypatch, NS_METRICS_BACKEND="postgres")
    status = composed.registry.get("product_metrics")
    assert status.state == "failed" and status.reason == "product_metrics_settings_invalid"
    assert composed.app.state.copilot_usage_sink is None


def test_the_data_origin_setting_wins_over_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed = _compose(monkeypatch, NS_METRICS_BACKEND="memory", NS_METRICS_DATA_ORIGIN="real")
    assert _plane(composed).data_origin == "real"


def test_cosmos_unavailable_outside_local_disables_and_boots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    composed = _compose(monkeypatch, env="dev")
    status = composed.registry.get("product_metrics")
    assert status.state == "disabled" and not status.blocks_readiness
    assert composed.app.state.copilot_usage_sink is None
    assert isinstance(_plane(composed).reason, str)
