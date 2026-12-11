"""Coerce an object-store-like argument to the neutral ``ObjectStore`` port (PRP-88 item 3).

Consumers (archive sink, quarantine store, archive reader, replay reader, lifecycle backend) take
an ``ObjectStore``, but callers and existing tests still hand them an SDK-shaped blob container
(``upload_blob`` / ``list_blobs`` / ``download_blob`` / ``get_blob_client``). ``as_object_store``
wraps such an object in the Azure adapter.

This module is vendor-neutral: the adapter module is loaded by an explicit string name, with no
``import`` statement naming Azure (pattern: ``neurosphere_core.search.azure.fallback``).
"""

from __future__ import annotations

import importlib
from typing import Final

from neurosphere_core.objectstore.ports import ObjectStore

__all__ = ["ObjectStoreSource", "as_object_store", "underlying_error"]

#: An ``ObjectStore`` or an SDK-shaped blob container. Deliberately wide (``object``) so existing
#: callers that pass a raw ``ContainerClient`` or a test fake type-check; ``as_object_store``
#: validates at runtime.
ObjectStoreSource = ObjectStore | object

_ADAPTER_MODULE: Final = "neurosphere_core.platform.azure.objectstore"
_SDK_MARKERS: Final = ("upload_blob", "list_blobs", "download_blob", "get_blob_client")


def underlying_error(exc: BaseException) -> BaseException:
    """The SDK failure an adapter's taxonomy error was raised from, else ``exc`` itself.

    Call sites whose behaviour for non-transient failures is "crash with the original error" (the
    archive sink, the quarantine sink) re-raise this instead of the adapter's ``ForbiddenError``.
    """
    return exc.__cause__ or exc


def as_object_store(obj: object) -> ObjectStore:
    """``obj`` itself when it already satisfies the port, else an adapter over an SDK container."""
    if isinstance(obj, ObjectStore):
        return obj
    if any(hasattr(obj, marker) for marker in _SDK_MARKERS):
        module = importlib.import_module(_ADAPTER_MODULE)
        adapter: ObjectStore = module.AzureBlobObjectStore(obj)
        return adapter
    raise TypeError(f"{type(obj).__name__} is neither an ObjectStore nor an SDK blob container")
