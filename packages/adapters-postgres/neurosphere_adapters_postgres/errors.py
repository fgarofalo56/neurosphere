"""PostgreSQL failures as the neutral taxonomy. No message echoes driver text, host, user or SQL.

``translate_pg_error`` maps one exception and ``translating_pg`` wraps a block. They are
deliberately NOT registered with ``neurosphere_core.clients.errors``: a registered translator
stops the Azure one from loading lazily in the same process.

``translating_pg`` raises ``from None``: driver messages carry user names, addresses, statement
text and rejected values, so the original must not be printed as the cause. The SQLSTATE is kept
in the message for diagnosis.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Final

import asyncpg
from asyncpg.exceptions import ClientConfigurationError
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InternalError,
    InvalidSchemaError,
    NeuroSphereError,
)
from neurosphere_core.platform.errors import AlreadyExistsError, PortUnavailableError

__all__ = [
    "REASON_AUTH_MISSING",
    "REASON_CONFIG",
    "REASON_SCHEMA_DRIFT",
    "REASON_UNAVAILABLE",
    "SchemaDriftError",
    "translate_pg_error",
    "translating_pg",
]

REASON_UNAVAILABLE: Final = "postgres_unavailable"
REASON_SCHEMA_DRIFT: Final = "postgres_schema_drift"
REASON_AUTH_MISSING: Final = "postgres_auth_missing"
#: Permanent: the client settings are unusable. ``load_postgres_settings`` uses the same reason.
REASON_CONFIG: Final = "postgres_config"

#: connection, read-only server (failover), rollback (deadlock, serialization), resources,
#: lock not available, operator intervention (shutdown, cancelled), system error, no such database
_TRANSIENT: Final = ("08", "25006", "3D000", "40", "53", "55", "57", "58")
_FORBIDDEN: Final = ("28", "42501")
#: data exceptions (includes NUL in jsonb), constraint violations, over-long index keys
_INVALID: Final = ("22", "23", "54")
#: undefined schema, table, column, function: the migrations were not applied
_SCHEMA: Final = ("3F000", "42P01", "42703", "42883")


class SchemaDriftError(PortUnavailableError):
    """The database schema is not the one this build ships (``postgres_schema_drift``)."""

    def __init__(self, detail: str) -> None:
        super().__init__(REASON_SCHEMA_DRIFT, detail)


def _from_sqlstate(code: str) -> NeuroSphereError:
    suffix = f"(SQLSTATE {code})"
    if code == "23505":
        return AlreadyExistsError(f"a document with this key already exists {suffix}")
    if code.startswith(_TRANSIENT):
        return DependencyTransientError(
            f"the database is unavailable {suffix}", reason=REASON_UNAVAILABLE
        )
    if code.startswith(_FORBIDDEN):
        return ForbiddenError(f"the database refused the credential or the operation {suffix}")
    if code.startswith(_INVALID):
        return InvalidSchemaError(f"the database cannot store or compare this value {suffix}")
    if code in _SCHEMA:
        return SchemaDriftError(f"the database schema is missing or incomplete {suffix}")
    return InternalError(f"the database rejected a statement {suffix}", reason="postgres_error")


def translate_pg_error(exc: BaseException) -> NeuroSphereError | None:
    """The taxonomy error for ``exc``; ``None`` when it is no database or transport failure."""
    if isinstance(exc, NeuroSphereError):
        return exc
    if isinstance(exc, asyncpg.PostgresError):
        return _from_sqlstate(str(getattr(exc, "sqlstate", None) or "XX000"))
    if isinstance(exc, ClientConfigurationError):  # an InterfaceError, but retrying cannot help
        return PortUnavailableError(
            REASON_CONFIG, "the database connection settings cannot be used (check the CA file)"
        )
    if isinstance(exc, asyncpg.DataError):
        return InvalidSchemaError("the database cannot store or compare this value")
    if isinstance(
        exc, asyncpg.InterfaceError | asyncpg.InternalClientError | OSError | TimeoutError
    ):
        return DependencyTransientError(
            "the database is unreachable or timed out", reason=REASON_UNAVAILABLE
        )
    return None


@contextmanager
def translating_pg() -> Iterator[None]:
    """Re-raise mapped failures as taxonomy errors; anything else passes through unchanged."""
    try:
        yield
    except NeuroSphereError:
        raise
    except Exception as exc:
        mapped = translate_pg_error(exc)
        if mapped is None:
            raise
        raise mapped from None
