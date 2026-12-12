"""Error translation: the mapping, and that nothing from the driver reaches the message."""

from __future__ import annotations

import subprocess
import sys
import traceback

import asyncpg
import pytest
from asyncpg.exceptions import ClientConfigurationError
from neurosphere_adapters_postgres.errors import (
    SchemaDriftError,
    translate_pg_error,
    translating_pg,
)
from neurosphere_core.errors import (
    DependencyTransientError,
    ForbiddenError,
    InternalError,
    InvalidSchemaError,
    NeuroSphereError,
    StaleVersionError,
)
from neurosphere_core.platform.errors import AlreadyExistsError, PortUnavailableError

LEAK = "host=10.1.2.3 user=ns_app SELECT secret_column"
TRANSIENT = (DependencyTransientError, "postgres_unavailable")

CASES: list[tuple[BaseException, type[NeuroSphereError], str | None]] = [
    (asyncpg.UniqueViolationError(LEAK), AlreadyExistsError, "already_exists"),
    (asyncpg.ConnectionDoesNotExistError(LEAK), *TRANSIENT),
    (asyncpg.CannotConnectNowError(LEAK), *TRANSIENT),
    (asyncpg.AdminShutdownError(LEAK), *TRANSIENT),
    (asyncpg.QueryCanceledError(LEAK), *TRANSIENT),
    (asyncpg.TooManyConnectionsError(LEAK), *TRANSIENT),
    (asyncpg.DeadlockDetectedError(LEAK), *TRANSIENT),
    (asyncpg.SerializationError(LEAK), *TRANSIENT),
    (asyncpg.LockNotAvailableError(LEAK), *TRANSIENT),
    (asyncpg.ReadOnlySQLTransactionError(LEAK), *TRANSIENT),
    (asyncpg.InterfaceError(LEAK), *TRANSIENT),
    (ClientConfigurationError(LEAK), PortUnavailableError, "postgres_config"),
    (asyncpg.InternalClientError(LEAK), *TRANSIENT),
    (ConnectionRefusedError(LEAK), *TRANSIENT),
    (OSError(LEAK), *TRANSIENT),
    (TimeoutError(LEAK), *TRANSIENT),
    (asyncpg.InvalidPasswordError(LEAK), ForbiddenError, None),
    (asyncpg.InvalidAuthorizationSpecificationError(LEAK), ForbiddenError, None),
    (asyncpg.InsufficientPrivilegeError(LEAK), ForbiddenError, None),
    (asyncpg.UntranslatableCharacterError(LEAK), InvalidSchemaError, None),
    (asyncpg.CharacterNotInRepertoireError(LEAK), InvalidSchemaError, None),
    (asyncpg.CheckViolationError(LEAK), InvalidSchemaError, None),
    (asyncpg.DataError(LEAK), InvalidSchemaError, None),
    (asyncpg.UndefinedTableError(LEAK), SchemaDriftError, "postgres_schema_drift"),
    (asyncpg.PostgresSyntaxError(LEAK), InternalError, "postgres_error"),
    (asyncpg.PostgresError(LEAK), InternalError, "postgres_error"),
]


def _raise(exc: BaseException) -> None:
    raise exc


@pytest.mark.parametrize(
    ("raised", "expected", "reason"), CASES, ids=[type(case[0]).__name__ for case in CASES]
)
def test_mapping_without_driver_text(
    raised: BaseException, expected: type[NeuroSphereError], reason: str | None
) -> None:
    with pytest.raises(NeuroSphereError) as caught, translating_pg():
        _raise(raised)
    error = caught.value
    assert type(error) is expected
    assert error.reason == reason
    printed = "".join(traceback.format_exception(error))
    for part in ("10.1.2.3", "ns_app", "secret_column"):
        assert part not in f"{error} {error.detail} {error!r} {printed}"
    assert error.to_problem_details("corr-1").code == expected.code


def test_class_relations_callers_rely_on() -> None:
    assert isinstance(translate_pg_error(asyncpg.UniqueViolationError("x")), StaleVersionError)
    assert issubclass(SchemaDriftError, PortUnavailableError)


def test_other_errors_pass_through_unchanged() -> None:
    assert translate_pg_error(KeyError("x")) is None
    original = ForbiddenError("mine")
    with pytest.raises(ForbiddenError) as caught, translating_pg():
        _raise(original)
    assert caught.value is original
    with pytest.raises(KeyError), translating_pg():
        _raise(KeyError("x"))


def test_importing_the_adapter_keeps_the_azure_translator_lazy() -> None:
    """Registering a translator would stop ``clients.errors`` from loading the Azure one."""
    code = (
        "import neurosphere_adapters_postgres.errors, neurosphere_adapters_postgres.pool;"
        "import neurosphere_core.clients.errors as e;"
        "from azure.core.exceptions import ServiceRequestError;"
        "raise SystemExit(0 if e.translate_sdk_error(ServiceRequestError('x')) else 1)"
    )
    result = subprocess.run(  # noqa: S603 - fixed argv, no untrusted input
        [sys.executable, "-c", code], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
