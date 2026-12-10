"""PRP-87 item 6: the SDK error translator is a registry; the Azure mapping is unchanged."""

from __future__ import annotations

import subprocess
import sys
import textwrap
from typing import Any

import pytest
from azure.core.exceptions import (
    ClientAuthenticationError,
    HttpResponseError,
    ServiceRequestError,
)
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from neurosphere_core.clients import errors as registry
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    NeuroSphereError,
    NotFoundError,
    RateLimitedError,
    StaleVersionError,
)
from neurosphere_core.platform.azure.errors import azure_error_translator


def _http(status: int, headers: dict[str, str] | None = None) -> HttpResponseError:
    exc = HttpResponseError(message="sdk text that must never be echoed")
    exc.status_code = status

    # The translator reads ``exc.headers`` (Cosmos errors carry it), as it did before the move.
    exc.headers = headers or {}  # type: ignore[attr-defined]
    return exc


class _Counting:
    """Records calls; maps ``KeyError`` to a taxonomy error."""

    def __init__(self) -> None:
        self.calls = 0

    def translate(self, exc: BaseException) -> NeuroSphereError | None:
        self.calls += 1
        return NotFoundError("custom") if isinstance(exc, KeyError) else None

    def is_not_found(self, exc: BaseException) -> bool:
        return isinstance(exc, KeyError)


@pytest.fixture
def empty_registry(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    fresh: list[Any] = []
    monkeypatch.setattr(registry, "_translators", fresh)
    monkeypatch.setattr(registry, "_default_state", {"done": True, "loader": None})
    return fresh


@pytest.fixture
def unloaded_registry(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """An empty registry whose default provider has not been loaded yet."""
    fresh: list[Any] = []
    monkeypatch.setattr(registry, "_translators", fresh)
    monkeypatch.setattr(registry, "_default_state", {"done": False, "loader": None})
    return fresh


def _missing(name: str) -> Any:
    def import_module(module: str) -> None:
        raise ModuleNotFoundError(f"No module named {name!r}", name=name)

    return import_module


def test_a_missing_provider_sdk_leaves_the_registry_empty(
    unloaded_registry: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(registry.importlib, "import_module", _missing("azure.cosmos"))
    assert registry.translate_sdk_error(_http(429)) is None
    assert registry._default_state == {"done": True, "loader": None}  # pyright: ignore[reportPrivateUsage]


def test_a_broken_provider_import_is_loud_and_retried(
    unloaded_registry: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(registry.importlib, "import_module", _missing("neurosphere_core.oops"))
    with pytest.raises(ModuleNotFoundError):
        registry.translate_sdk_error(_http(429))
    assert registry._default_state == {"done": False, "loader": None}  # pyright: ignore[reportPrivateUsage]

    # The next call retries the load (the provider module registers itself when it imports).
    def provider_import(module: str) -> None:
        registry.register_translator(azure_error_translator)

    monkeypatch.setattr(registry.importlib, "import_module", provider_import)
    assert isinstance(registry.translate_sdk_error(_http(429)), RateLimitedError)
    assert registry._default_state == {"done": True, "loader": None}  # pyright: ignore[reportPrivateUsage]


def test_azure_mapping_is_unchanged() -> None:
    assert isinstance(registry.translate_sdk_error(ClientAuthenticationError("x")), ForbiddenError)
    assert isinstance(registry.translate_sdk_error(_http(401)), ForbiddenError)
    assert isinstance(registry.translate_sdk_error(_http(412)), StaleVersionError)
    throttled = registry.translate_sdk_error(_http(429, {"x-ms-retry-after-ms": "2500"}))
    assert isinstance(throttled, RateLimitedError)
    assert throttled.retry_after_seconds == 2
    unhinted = registry.translate_sdk_error(_http(429))
    assert isinstance(unhinted, RateLimitedError)
    assert unhinted.retry_after_seconds == 1
    for exc in (
        _http(503),
        _http(408),
        ServiceRequestError("x"),
        TimeoutError(),
        ConnectionError(),
    ):
        mapped = registry.translate_sdk_error(exc)
        assert isinstance(mapped, DependencyTransientError)
    assert registry.translate_sdk_error(_http(404)) is None
    assert registry.translate_sdk_error(ValueError("x")) is None


def test_neurosphere_error_passes_through() -> None:
    original = ForbiddenError("mine")
    assert registry.translate_sdk_error(original) is original


def _raise(exc: BaseException) -> None:
    raise exc


def test_translating_chains_and_passes_unmapped_through() -> None:
    cause = _http(429)
    with pytest.raises(RateLimitedError) as caught, registry.translating():
        _raise(cause)
    assert caught.value.__cause__ is cause
    with pytest.raises(ValueError), registry.translating():
        _raise(ValueError("unmapped"))
    with pytest.raises(CosmosResourceNotFoundError), registry.translating():
        _raise(CosmosResourceNotFoundError(message="gone"))  # a 404 is NOT translated


def test_not_found_predicate_matches_exactly_the_cosmos_exception() -> None:
    assert registry.is_not_found(CosmosResourceNotFoundError(message="gone"))
    assert not registry.is_not_found(_http(404))
    assert not registry.is_not_found(KeyError("x"))
    assert azure_error_translator.is_not_found(CosmosResourceNotFoundError(message="gone"))


def test_registration_is_idempotent_and_first_match_wins(empty_registry: list[Any]) -> None:
    first, second = _Counting(), _Counting()
    registry.register_translator(first)
    registry.register_translator(first)
    registry.register_translator(second)
    assert empty_registry == [first, second]
    mapped = registry.translate_sdk_error(KeyError("k"))
    assert isinstance(mapped, NotFoundError)
    assert (first.calls, second.calls) == (1, 0)
    assert registry.is_not_found(KeyError("k"))
    assert registry.translate_sdk_error(ValueError("v")) is None


def test_empty_registry_without_a_provider_maps_nothing(empty_registry: list[Any]) -> None:
    assert registry.translate_sdk_error(_http(429)) is None
    assert not registry.is_not_found(CosmosResourceNotFoundError(message="gone"))
    assert empty_registry == []


def test_fresh_interpreter_importing_only_clients_still_maps_azure_errors() -> None:
    script = textwrap.dedent(
        """
        import sys
        import neurosphere_core.clients as clients
        from azure.core.exceptions import HttpResponseError
        from neurosphere_core.errors import RateLimitedError

        assert "neurosphere_core.platform.azure" not in sys.modules
        exc = HttpResponseError(message="x")
        exc.status_code = 429
        mapped = clients.translate_sdk_error(exc)
        assert isinstance(mapped, RateLimitedError), mapped
        assert "neurosphere_core.platform.azure" in sys.modules
        print("ok")
        """
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=120, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"
