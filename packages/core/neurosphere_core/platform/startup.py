"""Platform startup: the one asynchronous step a backend package runs before the API is ready.

A non-Azure backend package may register a factory for :data:`PLATFORM_STARTUP`. The API
composition then declares the step (named by :attr:`PlatformStartup.step`), marks it ``pending``,
runs :meth:`PlatformStartup.prepare` in its background startup and blocks ``/readyz`` until it
ends. Azure registers none: its container step is part of the composition itself.

The key is deliberately not a ``PortName`` member: it is no port a builder can ask for, and that
enum is the closed list of the platform's ports. Import-light, no vendor SDK.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final, Protocol, cast, runtime_checkable

from neurosphere_core.platform.registry import PortName

__all__ = ["PLATFORM_STARTUP", "PlatformStartup"]


class _StartupKey(StrEnum):
    platform_startup = "platform_startup"


#: The registry key. Typed as a ``PortName`` because the registry keys on the string value.
PLATFORM_STARTUP: Final = cast(PortName, _StartupKey.platform_startup)


@runtime_checkable
class PlatformStartup(Protocol):
    """What the factory returns. The factory itself does no I/O and reports no failure: a
    configuration problem is raised by :meth:`prepare`, so it becomes a readiness reason."""

    @property
    def step(self) -> str:
        """The step name shown by readiness (a reason-code shaped name, such as ``postgres``)."""
        ...

    async def prepare(self) -> None:
        """Verify the platform's stores and start its background work; never change a schema.

        Raises ``PortUnavailableError`` whose ``reason`` is the code readiness reports.
        """
        ...
