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
from typing import TYPE_CHECKING

from neurosphere_core.errors import NeuroSphereError

if TYPE_CHECKING:
    from neurosphere_core.platform.errors import ErrorTranslator

__all__ = ["is_not_found", "register_translator", "translate_sdk_error", "translating"]

#: Module that registers the Azure translator on import (loaded lazily when nothing registered).
_DEFAULT_PROVIDER_MODULE = "neurosphere_core.platform.azure.errors"

_translators: list[ErrorTranslator] = []
# Re-entrant: importing the default provider calls ``register_translator`` on the same thread.
_lock = threading.RLock()
_default_state = {"loading": False, "done": False}


def register_translator(translator: ErrorTranslator) -> None:
    """Add ``translator`` to the registry (idempotent; first registered is consulted first)."""
    with _lock:
        if translator not in _translators:
            _translators.append(translator)


def _ensure_default() -> None:
    """Load the Azure translator once if no provider has registered one (thread-safe)."""
    if _default_state["done"]:
        return
    with _lock:
        if _default_state["done"] or _default_state["loading"]:
            return
        _default_state["loading"] = True
        try:
            if not _translators:
                try:
                    importlib.import_module(_DEFAULT_PROVIDER_MODULE)
                except ImportError:
                    pass  # provider SDK absent: the registry stays empty
        finally:
            _default_state["loading"] = False
            _default_state["done"] = True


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
