"""The errors of this package. The text is the reason code: no name, path, URL or value.

:func:`contained` is how provider calls fail. ``raise ... from None`` hides the inner exception
from a traceback but keeps it on ``__context__``, where an error reporter that walks the chain
could read a URL. Here the package error is raised after the ``except`` block has ended.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Final, TypeVar

from neurosphere_core.errors import DependencyTransientError
from neurosphere_core.platform.errors import PortUnavailableError
from neurosphere_core.platform.secret_refs import REFERENCE_INVALID

__all__ = [
    "CREDENTIAL_UNAVAILABLE",
    "IDENTITY_UNAVAILABLE",
    "IDENTITY_UNCONFIGURED",
    "REFERENCE_INVALID",
    "SETTINGS_INVALID",
    "STATIC_CREDENTIAL",
    "SecretReaderUnavailableError",
    "WorkloadIdentityError",
    "config_error",
    "contained",
]

#: A reader could not return the value (the provider refused, failed or answered nonsense).
CREDENTIAL_UNAVAILABLE: Final = "credential_unavailable"
#: The deployment's identity could not be proven or exchanged just now.
IDENTITY_UNAVAILABLE: Final = "workload_identity_unavailable"
#: No identity mechanism is configured; there is no fallback to one the operator did not name.
IDENTITY_UNCONFIGURED: Final = "workload_identity_unconfigured"
SETTINGS_INVALID: Final = "cloudauth_config"
#: A secret value sits in a setting where only a reference or an identity is allowed.
STATIC_CREDENTIAL: Final = "static_credential_refused"

# Module TypeVar, not a PEP 695 parameter (CodeQL: uninitialized local in nested functions).
_T = TypeVar("_T")


class SecretReaderUnavailableError(PortUnavailableError):
    """The one error of every secret reader. ``reason`` is ``credential_reference_invalid`` for a
    reference refused before any call, else ``credential_unavailable``."""

    def __init__(self, reason: str = CREDENTIAL_UNAVAILABLE) -> None:
        super().__init__(reason, reason)


class WorkloadIdentityError(DependencyTransientError):
    """A token or temporary credential could not be obtained; the caller may try again."""

    def __init__(self) -> None:
        super().__init__(IDENTITY_UNAVAILABLE, reason=IDENTITY_UNAVAILABLE)


def config_error(reason: str, variable: str, rule: str) -> PortUnavailableError:
    """A refused setting: names the variable and the rule, never the value."""
    return PortUnavailableError(reason, f"{variable} {rule}")


async def contained(  # noqa: UP047
    operation: Awaitable[_T],
    kept: type[Exception],
    replacement: Callable[[], Exception],
) -> _T:
    """``operation``'s result. ``kept`` passes, without its chain; everything else (timeouts,
    transport errors, SDK errors) becomes ``replacement()`` with no chain at all."""
    failure: Exception
    try:
        return await operation
    except kept as exc:
        failure = exc
    except Exception:
        failure = replacement()
    failure.__cause__ = failure.__context__ = None
    raise failure.with_traceback(None)
