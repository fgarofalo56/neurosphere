"""Silences the HTTP and SDK loggers while this package talks to a provider.

``httpx`` logs every request URL at INFO (a secret name), ``httpcore`` the host, and ``botocore``
the headers, the canonical request and response bodies at DEBUG (a secret value). A filter drops
every record those libraries make inside :func:`quiet`. The mark is a context variable: it follows
``asyncio.to_thread`` and leaves the logs of every other task alone.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Final

__all__ = ["quiet"]

_ROOTS: Final = ("httpx", "httpcore", "botocore", "boto3", "urllib3", "google", "requests")
#: Created on first use by their library, so named here as well.
_KNOWN: Final = (
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
    "botocore.auth",
    "botocore.credentials",
    "botocore.endpoint",
    "botocore.hooks",
    "botocore.httpsession",
    "botocore.parsers",
    "botocore.regions",
    "botocore.retryhandler",
    "botocore.tokens",
    "urllib3.connectionpool",
    "urllib3.util.retry",
)
_ACTIVE: ContextVar[bool] = ContextVar("ns_cloudauth_quiet", default=False)


class _DropWhileActive(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not _ACTIVE.get()


_FILTER: Final = _DropWhileActive()


def _attach() -> None:
    # A filter acts only on records made on its own logger, so every child needs it.
    found = [name for name in list(logging.root.manager.loggerDict) if name.split(".")[0] in _ROOTS]
    for name in (*_ROOTS, *_KNOWN, *found):
        logging.getLogger(name).addFilter(_FILTER)  # adding twice is a no-op


@contextmanager
def quiet() -> Iterator[None]:
    _attach()
    mark = _ACTIVE.set(True)
    try:
        yield
    finally:
        _ACTIVE.reset(mark)
