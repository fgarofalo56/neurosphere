"""``KafkaSettings``: the ``NS_KAFKA_*`` environment, validated per deployment environment.

Use :func:`load_kafka_settings` with ``Settings.env``. The environment name is never read from an
``NS_KAFKA_*`` variable, so nothing in the environment can relax the plaintext rule. Errors name the
variable and the rule, never the value.
"""

from __future__ import annotations

from typing import Any, Final, Literal, Self

from neurosphere_core.errors import InvalidSchemaError, ValidationIssue
from pydantic import Field, ValidationError, model_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

__all__ = [
    "DEFAULT_GROUP_ID",
    "EnvironmentName",
    "KafkaSettings",
    "load_kafka_settings",
]

#: The ingestion worker's consumer group (``IngestionSettings.consumer_group``).
DEFAULT_GROUP_ID: Final = "normalizer"
EnvironmentName = Literal["local", "dev", "test", "staging", "prod"]

#: Kafka's own topic-name rule.
_TOPIC: Final = r"\A[A-Za-z0-9._-]{1,249}\Z"


class KafkaSettings(BaseSettings):
    """Connection settings. ``environment`` comes only from the caller, never from the env."""

    model_config = SettingsConfigDict(
        env_prefix="NS_KAFKA_",
        env_ignore_empty=True,
        frozen=True,
        extra="forbid",
        hide_input_in_errors=True,
        regex_engine="python-re",
    )

    environment: EnvironmentName
    # No "@" or "://": a URL with credentials pasted here must not be accepted.
    bootstrap_servers: str = Field(pattern=r"\A[A-Za-z0-9._:,\[\]-]{1,2048}\Z")
    topic: str = Field(default="telemetry", pattern=_TOPIC)
    #: None lets the consumer fall back to the ingestion worker's group.
    group_id: str | None = Field(default=None, min_length=1, max_length=255)
    siem_topic: str = Field(default="neurosphere-audit", pattern=_TOPIC)
    client_id: str = Field(default="neurosphere", pattern=r"\A[A-Za-z0-9._-]{1,255}\Z")
    security_protocol: Literal["plaintext", "ssl"] = "ssl"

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
    def _local_protocol_default(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("security_protocol") is None:
            local = data.get("environment") == "local"
            return {**data, "security_protocol": "plaintext" if local else "ssl"}
        return data

    @model_validator(mode="after")
    def _plaintext_only_local(self) -> Self:
        if self.environment != "local" and self.security_protocol == "plaintext":
            raise ValueError(
                "NS_KAFKA_SECURITY_PROTOCOL=plaintext is allowed only when NS_ENV is local"
            )
        return self


def load_kafka_settings(environment: EnvironmentName) -> KafkaSettings:
    """Read ``NS_KAFKA_*`` for ``environment`` (pass ``Settings.env``).

    A violation is ``invalid_schema`` with reason ``kafka_config``.
    """
    issues: list[ValidationIssue]
    try:
        # bootstrap_servers comes from the environment source.
        return KafkaSettings(environment=environment)  # pyright: ignore[reportCallIssue]
    except ValidationError as exc:
        issues = []
        for error in exc.errors(include_url=False, include_context=False, include_input=False):
            field = "_".join(str(part) for part in error["loc"]).upper()
            rule = f"NS_KAFKA_{field}: {error['msg']}" if field else error["msg"]
            issues.append(ValidationIssue("/" + field.lower(), rule))
    raise InvalidSchemaError("the Kafka settings are invalid", errors=issues, reason="kafka_config")
