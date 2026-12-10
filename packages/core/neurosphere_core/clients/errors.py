"""Translate SDK exceptions into the PRP-01 taxonomy. Messages never echo SDK text.

This module is vendor-neutral (PRP-87 item 6): it holds a registry of translators that follow the
``neurosphere_core.platform.errors.ErrorTranslator`` Protocol. A provider registers its translator
when it is imported (``neurosphere_core.platform.azure`` registers the Azure one).

Callers that never import a provider keep today's behaviour: the first time the registry is
consulted while empty, the Azure translator module is loaded by path (a no-op when the Azure SDK
is not installed). Loading is thread-safe and happens at most once.
"""

from __future__ import annotations

import importlib
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from neurosphere_core.errors import NeuroSphereError

if TYPE_CHECKING:
    from neurosphere_core.platform.errors import ErrorTranslator

__all__ = ["is_not_found", "register_translator", "translate_sdk_error", "translating"]

#: Module that registers the Azure translator on import (loaded lazily when nothing registered).
_DEFAULT_PROVIDER_MODULE = "neurosphere_core.platform.azure.errors"

#: Top-level package whose absence means "provider SDK not installed" (the only swallowed error).
_DEFAULT_PROVIDER_SDK = "azure"

_translators: list[ErrorTranslator] = []
_lock = threading.RLock()
_loaded = threading.Condition(_lock)
# ``loader`` is the ident of the thread importing the default provider (``None`` when idle).
_default_state: dict[str, Any] = {"done": False, "loader": None}


def register_translator(translator: ErrorTranslator) -> None:
    """Add ``translator`` to the registry (idempotent; first registered is consulted first)."""
    with _lock:
        if translator not in _translators:
            _translators.append(translator)


def _claim_default_load() -> bool:
    """True when this thread must import the default provider; waits out another thread's load."""
    me = threading.get_ident()
    with _loaded:
        while not _default_state["done"]:
            loader = _default_state["loader"]
            if loader == me:
                return False  # re-entry from inside the provider import
            if loader is None:
                if _translators:
                    _default_state["done"] = True
                    return False
                _default_state["loader"] = me
                return True
            _loaded.wait()
        return False


def _ensure_default() -> None:
    """Load the Azure translator once if no provider has registered one (thread-safe).

    The import runs outside the registry lock: a provider registering itself from another
    thread's import must never wait on a thread that holds this lock while importing. Only a
    missing provider SDK is tolerated; any other import failure propagates and is retried on the
    next call, so a broken provider never silently disables translation.
    """
    if _default_state["done"] or not _claim_default_load():
        return
    loaded = False
    try:
        importlib.import_module(_DEFAULT_PROVIDER_MODULE)
        loaded = True
    except ModuleNotFoundError as exc:
        if (exc.name or "").partition(".")[0] != _DEFAULT_PROVIDER_SDK:
            raise
        loaded = True  # provider SDK absent: the registry stays empty, by design
    finally:
        with _loaded:
            _default_state["loader"] = None
            _default_state["done"] = loaded
            _loaded.notify_all()


def _snapshot() -> tuple[ErrorTranslator, ...]:
    _ensure_default()
    with _lock:
        return tuple(_translators)


def translate_sdk_error(exc: BaseException) -> NeuroSphereError | None:
    """Return the taxonomy error for ``exc``, or ``None`` when it is not a mapped SDK failure."""
    if isinstance(exc, NeuroSphereError):
        return exc
    for translator in _snapshot():
        mapped = translator.translate(exc)
        if mapped is not None:
            return mapped
    return None


def is_not_found(exc: BaseException) -> bool:
    """True when a registered translator recognises ``exc`` as the store's "item not found".

    Translators opt in with an optional ``is_not_found(exc) -> bool`` method; without one (or
    with none registered) this is ``False``. Not part of ``translate_sdk_error``: a 404 still
    passes through :func:`translating` unchanged.
    """
    for translator in _snapshot():
        predicate = getattr(translator, "is_not_found", None)
        if predicate is not None and predicate(exc):
            return True
    return False


@contextmanager
def translating() -> Iterator[None]:
    """Re-raise mapped SDK failures as taxonomy errors (original chained); others pass through."""
    try:
        yield
    except NeuroSphereError:
        raise
    except Exception as exc:
        mapped = translate_sdk_error(exc)
        if mapped is None:
            raise
        raise mapped from exc
