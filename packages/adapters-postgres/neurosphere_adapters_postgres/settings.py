"""``PostgresSettings``: the ``NS_POSTGRES_*`` environment, validated per deployment environment.

Use :func:`load_postgres_settings` with ``Settings.env``. The environment name is never read from
an ``NS_POSTGRES_*`` variable, so nothing in the environment can relax the rules below:

* outside ``local`` a password is refused, whether it is set or only selected (``AUTH=password``);
  credentials come from the token provider (``neurosphere_adapters_cloudauth``);
* outside ``local`` ``SSLMODE`` defaults to ``verify-full`` and anything weaker than ``require`` is
  refused. ``verify-ca`` and ``verify-full`` read the CA file that ``PGSSLROOTCERT`` names (an
  asyncpg/libpq convention).

The password never appears in ``repr``, ``str`` or an error message.
"""

from __future__ import annotations

from typing import Any, Final, Literal, Self

from neurosphere_core.errors import InvalidSchemaError, ValidationIssue
from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

__all__ = [
    "DEFAULT_SCHEMA",
    "EnvironmentName",
    "PostgresSettings",
    "SslMode",
    "load_postgres_settings",
]

DEFAULT_SCHEMA: Final = "neurosphere"
EnvironmentName = Literal["local", "dev", "test", "staging", "prod"]
SslMode = Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]

_STRONG_SSL: Final = frozenset({"require", "verify-ca", "verify-full"})


class PostgresSettings(BaseSettings):
    """Connection settings. ``environment`` comes only from the caller, never from the env."""

    model_config = SettingsConfigDict(
        env_prefix="NS_POSTGRES_",
        env_ignore_empty=True,
        frozen=True,
        extra="forbid",
        hide_input_in_errors=True,
        populate_by_name=True,
        regex_engine="python-re",
    )

    environment: EnvironmentName
    # No "@", "?", "=" or "://": a DSN pasted into HOST would carry its password into repr.
    host: str = Field(pattern=r"\A(?!.*://)[A-Za-z0-9._:/-]{1,255}\Z")
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=63)
    user: str = Field(min_length=1, max_length=255)
    db_schema: str = Field(
        default=DEFAULT_SCHEMA,
        validation_alias="NS_POSTGRES_SCHEMA",
        pattern=r"\A[a-z][a-z0-9_]{0,62}\Z",
    )
    sslmode: SslMode = "verify-full"
    auth: Literal["password", "token"] = "token"
    password: SecretStr | None = None
    pool_max: int = Field(default=10, ge=1, le=200)
    statement_timeout_ms: int = Field(default=15_000, ge=1, le=600_000)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[Any, ...]:
        """Arguments, then the process environment without ``environment``. No files."""

        def env_without_environment() -> dict[str, Any]:
            return {k: v for k, v in env_settings().items() if k != "environment"}

        return init_settings, env_without_environment

    @model_validator(mode="before")
    @classmethod
    def _local_sslmode_default(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("sslmode") is None:
            local = data.get("environment") == "local"
            return {**data, "sslmode": "prefer" if local else "verify-full"}
        return data

    @field_validator("db_schema")
    @classmethod
    def _schema_not_reserved(cls, value: str) -> str:
        if value.startswith("pg_") or value == "information_schema":
            raise ValueError("SCHEMA names a schema that PostgreSQL reserves")
        return value

    @model_validator(mode="after")
    def _credentials_and_transport(self) -> Self:
        has_password = self.password is not None and bool(self.password.get_secret_value())
        if self.environment != "local":
            if has_password or self.auth == "password":
                raise ValueError("a database password is allowed only when NS_ENV is local")
            if self.sslmode not in _STRONG_SSL:
                raise ValueError("SSLMODE must be require or stronger when NS_ENV is not local")
        if self.auth == "password" and not has_password:
            raise ValueError("AUTH=password needs PASSWORD")
        if self.auth == "token" and has_password:
            raise ValueError("PASSWORD is set but AUTH is token")
        return self


def load_postgres_settings(environment: EnvironmentName) -> PostgresSettings:
    """Read ``NS_POSTGRES_*`` for ``environment`` (pass ``Settings.env``).

    A violation is ``invalid_schema`` with reason ``postgres_config``; it names the setting and the
    rule, never a value.
    """
    issues: list[ValidationIssue]
    try:
        # host, database and user come from the environment source.
        return PostgresSettings(environment=environment)  # pyright: ignore[reportCallIssue]
    except ValidationError as exc:
        issues = [
            ValidationIssue("/" + "/".join(str(part) for part in error["loc"]), error["msg"])
            for error in exc.errors(include_url=False, include_context=False, include_input=False)
        ]
    raise InvalidSchemaError(
        "the PostgreSQL settings are invalid", errors=issues, reason="postgres_config"
    )
