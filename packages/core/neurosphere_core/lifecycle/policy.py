"""Retention policy: customer-supplied, never defaulted (PRP-23 clarification 6).

A missing, empty or invalid policy loads as ``unset``. ``unset`` means: nothing is deleted or
expired by the engine, prompt/response bodies are not retained, and the status says so.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from neurosphere_core.lifecycle.models import Token


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RetentionRule(_Frozen):
    data_class: Token
    min_retention_days: int = Field(ge=0)
    max_retention_days: int = Field(ge=1)

    @model_validator(mode="after")
    def _ordered(self) -> RetentionRule:
        if self.max_retention_days < self.min_retention_days:
            raise ValueError("max_retention_days must be >= min_retention_days")
        return self


class RetentionPolicy(_Frozen):
    policy_version: str = Field(min_length=1, max_length=64)
    rules: tuple[RetentionRule, ...] = Field(min_length=1)
    #: Explicit customer opt-in; there is no default (the field is required).
    retain_prompt_response_bodies: bool

    @model_validator(mode="after")
    def _unique(self) -> RetentionPolicy:
        classes = [r.data_class for r in self.rules]
        if len(set(classes)) != len(classes):
            raise ValueError("duplicate data_class in rules")
        return self

    def rule_for(self, data_class: str) -> RetentionRule | None:
        return next((r for r in self.rules if r.data_class == data_class), None)


class PolicyState(_Frozen):
    status: Literal["set", "unset"]
    policy: RetentionPolicy | None = None
    #: Machine code when unset: ``not_configured`` or ``invalid``.
    problem: str | None = None

    @property
    def bodies_retained(self) -> bool:
        """Prompt/response bodies are retained only under a valid policy that opts in."""
        return self.policy is not None and self.policy.retain_prompt_response_bodies


UNSET = PolicyState(status="unset", problem="not_configured")


def load_policy(raw: Mapping[str, Any] | None) -> PolicyState:
    """Validate ``raw``; anything missing or malformed yields the unset state, never a default."""
    if not raw:
        return UNSET
    try:
        policy = RetentionPolicy.model_validate(dict(raw))
    except ValidationError:
        return PolicyState(status="unset", problem="invalid")
    return PolicyState(status="set", policy=policy)


def load_policy_file(path: str | Path | None) -> PolicyState:
    """Load a JSON retention policy file; unset, unreadable or invalid files fail closed to unset.

    ``problem`` is ``not_configured`` (no path), ``file_unreadable`` (missing, unreadable or not
    JSON) or ``invalid`` (valid JSON that is not a valid policy). Never raises, never defaults.
    """
    if path is None or not str(path).strip():
        return UNSET
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return PolicyState(status="unset", problem="file_unreadable")
    if not isinstance(raw, dict):
        return PolicyState(status="unset", problem="invalid")
    return load_policy(raw)


def load_policy_source(path: str | Path | None, inline: str | None) -> PolicyState:
    """Load the policy from a file path or from inline JSON text, whichever one is configured.

    The inline form is for a platform that hands a process settings but no files (an App Service
    site, issue 560). Both configured is ``ambiguous`` and loads as unset: two sources that could
    disagree are never ranked. Inline text that is not a JSON object is ``invalid``. Never raises.
    """
    has_path = path is not None and bool(str(path).strip())
    if inline is None or not inline.strip():
        return load_policy_file(path)
    if has_path:
        return PolicyState(status="unset", problem="ambiguous")
    try:
        raw = json.loads(inline)
    except ValueError:
        return PolicyState(status="unset", problem="invalid")
    if not isinstance(raw, dict):
        return PolicyState(status="unset", problem="invalid")
    return load_policy(raw)
