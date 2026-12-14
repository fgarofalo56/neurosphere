# GENERATED - do not edit.
# Source of truth: packages/contracts/schemas/ (JSON Schema 2020-12).
# Regenerate: python packages/contracts/scripts/generate.py
# Drift check: python packages/contracts/scripts/generate.py --check (ADR-0004).
# pyright: reportAssignmentType=false, reportInvalidTypeForm=false

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StrictStr

from ...catalog.v1 import common


class AgentId(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:agent:[a-z0-9._/=-]+$",
        ),
    ] = None
    """
    Agent canonical id.
    """


class AgentId3(RootModel[None]):
    root: Annotated[None, Field(None)] = None
    """
    Agent canonical id.
    """


class AgentVersionId(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:agent_version:[a-z0-9._/=-]+$",
        ),
    ] = None
    """
    Agent version canonical id.
    """


class AgentId4(RootModel[StrictStr]):
    root: Annotated[
        StrictStr,
        Field(
            max_length=512,
            pattern="^(commercial|government):[a-z0-9._-]+:[a-z0-9._-]+:agent:[a-z0-9._/=-]+$",
        ),
    ] = None
    """
    Agent canonical id.
    """


class AgentVersionId4(RootModel[None]):
    root: Annotated[None, Field(None)] = None
    """
    Agent version canonical id.
    """


class RegistrationCheckPipeline(BaseModel):
    """
    The CI run that asks.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    provider: Literal["github_actions", "azure_devops", "jenkins", "other"]
    run_ref: Annotated[StrictStr, Field(pattern="^[A-Za-z0-9._/-]{1,256}$")]


class RegistrationCheckRequest1(BaseModel):
    """
    A CI pipeline's question whether an agent or agent version is registered and in good standing (PRP-110; a policy read, served by PRP-129). Carries no scope field: cloud, customer and domain come from the server-derived identity. At least one of agent_id and agent_version_id must be set (Python validator check_registration_check_subject in tests/contracts/validators.py; JSON Schema anyOf-required rules are dropped by the generator). Nullable fields default to null.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    agent_id: AgentId | AgentId3 | None
    """
    Agent canonical id.
    """
    agent_version_id: AgentVersionId | None = None
    """
    Agent version canonical id.
    """
    semver: Annotated[
        StrictStr | None,
        Field(
            max_length=128,
            pattern="^[0-9]+\\.[0-9]+\\.[0-9]+([-+][A-Za-z0-9.+-]{1,64})?$",
        ),
    ] = None
    """
    Semantic version the pipeline is about to ship.
    """
    config_hash: Annotated[StrictStr | None, Field(pattern="^sha256:[a-f0-9]{64}$")] = None
    """
    Digest of the configuration the pipeline is about to ship.
    """
    environment: common.Environment
    pipeline: RegistrationCheckPipeline


class RegistrationCheckRequest2(BaseModel):
    """
    A CI pipeline's question whether an agent or agent version is registered and in good standing (PRP-110; a policy read, served by PRP-129). Carries no scope field: cloud, customer and domain come from the server-derived identity. At least one of agent_id and agent_version_id must be set (Python validator check_registration_check_subject in tests/contracts/validators.py; JSON Schema anyOf-required rules are dropped by the generator). Nullable fields default to null.
    """

    model_config = ConfigDict(
        extra="forbid",
    )
    schema_version: common.SchemaVersion
    agent_id: AgentId4 | None = None
    """
    Agent canonical id.
    """
    agent_version_id: AgentVersionId | AgentVersionId4 | None
    """
    Agent version canonical id.
    """
    semver: Annotated[
        StrictStr | None,
        Field(
            max_length=128,
            pattern="^[0-9]+\\.[0-9]+\\.[0-9]+([-+][A-Za-z0-9.+-]{1,64})?$",
        ),
    ] = None
    """
    Semantic version the pipeline is about to ship.
    """
    config_hash: Annotated[StrictStr | None, Field(pattern="^sha256:[a-f0-9]{64}$")] = None
    """
    Digest of the configuration the pipeline is about to ship.
    """
    environment: common.Environment
    pipeline: RegistrationCheckPipeline


class RegistrationCheckRequest(RootModel[RegistrationCheckRequest1 | RegistrationCheckRequest2]):
    root: Annotated[
        RegistrationCheckRequest1 | RegistrationCheckRequest2,
        Field(title="RegistrationCheckRequest"),
    ]
    """
    A CI pipeline's question whether an agent or agent version is registered and in good standing (PRP-110; a policy read, served by PRP-129). Carries no scope field: cloud, customer and domain come from the server-derived identity. At least one of agent_id and agent_version_id must be set (Python validator check_registration_check_subject in tests/contracts/validators.py; JSON Schema anyOf-required rules are dropped by the generator). Nullable fields default to null.
    """
