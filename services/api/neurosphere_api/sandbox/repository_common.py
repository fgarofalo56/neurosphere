"""Leaf allowlist definitions shared by ``repository`` and ``repository_cosmos``."""

from __future__ import annotations

from typing import Final

from neurosphere_core.errors import (
    InvalidSchemaError,
    ValidationIssue,
)

ALLOWED_DATABASE: Final = "sandbox-neurosphere"
ENTITIES_CONTAINER: Final = "sandbox-entities"
RELATIONS_CONTAINER: Final = "sandbox-relations"
ALLOWED_CONTAINERS: Final = frozenset({ENTITIES_CONTAINER, RELATIONS_CONTAINER})

MAX_PAGE_SIZE: Final = 100


def _refuse(kind: str) -> InvalidSchemaError:
    detail = f"{kind} is not in the sandbox allowlist"
    return InvalidSchemaError(
        detail, errors=[ValidationIssue(f"/{kind}", detail)], reason="sandbox_allowlist"
    )


def require_database(name: str) -> str:
    if name != ALLOWED_DATABASE:
        raise _refuse("database")
    return name


def require_container(name: str) -> str:
    if name not in ALLOWED_CONTAINERS:
        raise _refuse("container")
    return name
