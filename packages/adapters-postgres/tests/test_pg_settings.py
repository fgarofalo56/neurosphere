"""``PostgresSettings``: environment rules, defaults, and no password in any text."""

from __future__ import annotations

from typing import Any

import pytest
from neurosphere_adapters_postgres.settings import PostgresSettings, load_postgres_settings
from neurosphere_core.errors import InvalidSchemaError
from pydantic import SecretStr, ValidationError

MARKER = "Tr0ub4dor-marker"
BASE = {"HOST": "db.internal", "DATABASE": "neurosphere", "USER": "ns_app"}


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*BASE, "PORT", "SCHEMA", "SSLMODE", "AUTH", "PASSWORD", "POOL_MAX", "ENVIRONMENT"):
        monkeypatch.delenv(f"NS_POSTGRES_{name}", raising=False)


def _env(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for name, value in {**BASE, **values}.items():
        monkeypatch.setenv(f"NS_POSTGRES_{name}", value)


def _refusal(environment: Any) -> InvalidSchemaError:
    with pytest.raises(InvalidSchemaError) as caught:
        load_postgres_settings(environment)
    assert caught.value.reason == "postgres_config"
    return caught.value


def _construct(**values: Any) -> PostgresSettings:
    return PostgresSettings(**values)


def test_defaults_outside_local(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch)
    settings = load_postgres_settings("prod")
    assert settings.host == "db.internal"
    assert (settings.database, settings.user) == ("neurosphere", "ns_app")
    assert (settings.port, settings.db_schema) == (5432, "neurosphere")
    assert (settings.sslmode, settings.auth, settings.password) == ("verify-full", "token", None)


def test_local_password_and_every_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(
        monkeypatch,
        PORT="55432",
        SCHEMA="ns_one",
        AUTH="password",
        PASSWORD=MARKER,
        POOL_MAX="3",
        STATEMENT_TIMEOUT_MS="900",
    )
    settings = load_postgres_settings("local")
    assert (settings.port, settings.db_schema, settings.pool_max) == (55432, "ns_one", 3)
    assert settings.statement_timeout_ms == 900
    assert settings.sslmode == "prefer"
    assert settings.password is not None
    assert settings.password.get_secret_value() == MARKER


@pytest.mark.parametrize("environment", ["dev", "test", "staging", "prod"])
@pytest.mark.parametrize(
    "extra",
    [{"PASSWORD": MARKER}, {"AUTH": "password"}, {"AUTH": "password", "PASSWORD": MARKER}],
    ids=["value", "selected", "both"],
)
def test_password_is_refused_outside_local(
    monkeypatch: pytest.MonkeyPatch, environment: str, extra: dict[str, str]
) -> None:
    _env(monkeypatch, **extra)
    _refusal(environment)


@pytest.mark.parametrize("mode", ["disable", "allow", "prefer"])
def test_weak_tls_is_refused_outside_local(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    _env(monkeypatch, SSLMODE=mode)
    _refusal("staging")
    assert load_postgres_settings("local").sslmode == mode


@pytest.mark.parametrize("mode", ["require", "verify-ca", "verify-full"])
def test_strong_tls_is_accepted(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    _env(monkeypatch, SSLMODE=mode)
    assert load_postgres_settings("prod").sslmode == mode


def test_environment_variable_cannot_relax_the_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, AUTH="password", PASSWORD=MARKER, ENVIRONMENT="local")
    _refusal("prod")
    with pytest.raises(ValidationError):
        _construct()


@pytest.mark.parametrize(
    "schema",
    [
        "",
        "Public",
        "1a",
        "a-b",
        'a"b',
        "a b",
        "a\n",
        "a;drop",
        "é",
        "a" * 64,
        "pg_x",
        "information_schema",
    ],
)
def test_schema_must_be_a_plain_identifier(schema: str) -> None:
    with pytest.raises(ValidationError):
        _construct(environment="prod", host="h", database="d", user="u", db_schema=schema)


@pytest.mark.parametrize("host", [f"postgresql://u:{MARKER}@h/d", f"u:{MARKER}@h", "http://h"])
def test_a_dsn_is_not_a_host(monkeypatch: pytest.MonkeyPatch, host: str) -> None:
    _env(monkeypatch, HOST=host)
    error = _refusal("local")
    assert MARKER not in f"{error} {[issue.detail for issue in error.errors or ()]}"


def test_password_never_reaches_text(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _construct(
        environment="local",
        host="h",
        database="d",
        user="u",
        auth="password",
        password=SecretStr(MARKER),
    )
    assert MARKER not in f"{settings!r} {settings} {settings.model_dump()}"

    _env(monkeypatch, AUTH="password", PASSWORD=MARKER)
    error = _refusal("prod")
    details = [f"{issue.pointer} {issue.detail}" for issue in error.errors or ()]
    assert details
    assert MARKER not in f"{error!r} {error} {details}"
    assert error.__context__ is None
    with pytest.raises(ValidationError) as caught:
        _construct(environment="prod")
    assert MARKER not in f"{caught.value!r} {caught.value}"


def test_auth_and_password_must_agree(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, AUTH="password")
    _refusal("local")
    _env(monkeypatch, AUTH="password", PASSWORD="")
    _refusal("local")
    _env(monkeypatch, AUTH="token", PASSWORD=MARKER)
    _refusal("local")
