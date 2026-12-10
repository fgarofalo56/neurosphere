"""Adapter import-boundary definitions for the deployment-target ports work (PRP-85).

Product code outside the adapter modules must not import a cloud-vendor SDK or a
vendor database/broker driver: Fabric, Synapse, Databricks and Kubernetes targets sit
behind ports, and vendor SDKs live in adapters only. This module holds the rules and
the scanner; ``test_adapter_boundary.py`` enforces them.

Scanned roots (non-test first-party product packages):
    packages/core/neurosphere_core, services/api/neurosphere_api,
    services/workers/neurosphere_workers, services/docs-assistant/docs_assistant.

Excluded, deliberately:
    packages/contracts   generated Pydantic/JSON-schema code, no SDK imports.
    connectors/**        separately packaged reference connectors and SDKs; each is
                         vendor-specific by design (azure-monitor, aws-bedrock, ...).
    sandbox/             synthetic data generator, not deployed product code.
    scripts/, infra/     operator tooling, live gates and DR drills, not product code.
    test code            any ``tests``/``test`` path segment, ``test_*.py``,
                         ``*_test.py`` and ``conftest.py`` (in-package test dirs such
                         as ``neurosphere_core/recommendations/tests/`` included).

Ratchet: after PRP-85 merges, ``KNOWN_LEAKS`` and ``LEAK_CEILING`` are deletion-only
Tier-2. A later PRP removes only the entries it fixed and lowers the ceiling; the list
never grows (a new leak is fixed or moved into an adapter path, not added here).

Imports are found anywhere in the module: lazy imports inside functions count, and so do
imports under ``if TYPE_CHECKING:`` (a type-only import still couples the module to the
vendor package). Relative imports are skipped.
"""

from __future__ import annotations

import ast
import fnmatch
from collections.abc import Iterable, Iterator
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[2]

SCANNED_ROOTS: tuple[str, ...] = (
    "packages/core/neurosphere_core",
    "services/api/neurosphere_api",
    "services/workers/neurosphere_workers",
    "services/docs-assistant/docs_assistant",
)

# A module matches when it equals the root or starts with root + ".".
FORBIDDEN_ROOTS: tuple[str, ...] = (
    "azure",
    "boto3",
    "botocore",
    "aiobotocore",
    "google.cloud",
    "google.auth",
    "asyncpg",
    "aiokafka",
)

# fnmatch patterns on repo-relative POSIX paths ("*" also crosses "/").
ADAPTER_PATHS: tuple[str, ...] = (
    # Name-marked Cosmos adapters: any module with "cosmos" in its file name.
    "*cosmos*.py",
    # Cosmos-named package (hitl_cosmos/).
    "*/hitl_cosmos/*",
    # Name-marked Event Hubs adapters (publisher_eventhubs.py, siem_eventhubs.py).
    "*eventhubs*.py",
    # Key Vault secret adapters (keyvault.py in several packages).
    "*/keyvault.py",
    # Azure AI Search client and schema live in a vendor-named package.
    "packages/core/neurosphere_core/search/azure/*",
    # Platform package Azure adapter (PRP-85 item 1 creates the port beside it).
    "packages/core/neurosphere_core/platform/azure/*",
    # API runtime backends package (PRP-87).
    "services/api/neurosphere_api/runtime/backends/*",
    # Worker Azure backends (PRP-88); runtime/backends.py stays neutral and is NOT listed.
    "services/workers/neurosphere_workers/runtime/backends_azure.py",
    # API-package PostgreSQL stores (PRP-91); they import the adapter package, not a driver.
    "services/api/neurosphere_api/copilot/postgres_store.py",
    "services/api/neurosphere_api/reports/postgres_store.py",
    "services/api/neurosphere_api/sandbox/postgres_store.py",
    # Future vendor adapter packages.
    "packages/adapters-*/*",
)

NEUTRAL_PLATFORM = "packages/core/neurosphere_core/platform"

_TEST_DIRS = frozenset({"tests", "test"})


def _is_test_path(rel: PurePosixPath) -> bool:
    name = rel.name
    return (
        any(part in _TEST_DIRS for part in rel.parts[:-1])
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def is_forbidden(module: str) -> bool:
    return any(module == root or module.startswith(root + ".") for root in FORBIDDEN_ROOTS)


def is_adapter_path(rel_posix: str, patterns: Iterable[str] | None = None) -> bool:
    pats = ADAPTER_PATHS if patterns is None else tuple(patterns)
    return any(fnmatch.fnmatchcase(rel_posix, pattern) for pattern in pats)


def forbidden_imports(path: Path) -> list[str]:
    """Sorted forbidden modules imported anywhere in ``path`` (lazy, TYPE_CHECKING included)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names if is_forbidden(alias.name))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if is_forbidden(node.module):
                found.add(node.module)
            else:
                # `from google import cloud` imports google.cloud without naming it.
                for alias in node.names:
                    qualified = f"{node.module}.{alias.name}"
                    if is_forbidden(qualified):
                        found.add(qualified)
    return sorted(found)


def _iter_product_files(base: Path, repo_root: Path) -> Iterator[tuple[str, Path]]:
    for path in sorted(base.rglob("*.py")):
        if _is_test_path(PurePosixPath(path.relative_to(base).as_posix())):
            continue
        yield path.relative_to(repo_root).as_posix(), path


def scan_leaks(
    scanned_roots: Iterable[str] = SCANNED_ROOTS,
    repo_root: Path = REPO_ROOT,
    adapter_paths: Iterable[str] | None = None,
) -> dict[str, list[str]]:
    """Repo-relative path -> forbidden imports, for files outside the adapter paths."""
    leaks: dict[str, list[str]] = {}
    for root in scanned_roots:
        base = repo_root / root
        for rel, path in _iter_product_files(base, repo_root):
            if is_adapter_path(rel, adapter_paths):
                continue
            hits = forbidden_imports(path)
            if hits:
                leaks[rel] = hits
    return leaks


def scan_platform_package(repo_root: Path = REPO_ROOT) -> dict[str, list[str]]:
    """Forbidden imports under platform/ excluding platform/azure/**; empty when absent."""
    base = repo_root / NEUTRAL_PLATFORM
    if not base.is_dir():
        return {}
    leaks: dict[str, list[str]] = {}
    for rel, path in _iter_product_files(base, repo_root):
        if rel.startswith(NEUTRAL_PLATFORM + "/azure/"):
            continue
        hits = forbidden_imports(path)
        if hits:
            leaks[rel] = hits
    return leaks


# Path -> PRP that removes the leak. Regenerated from the tree at PRP-85 item 5.
# After PRP-85 merges this dict and LEAK_CEILING are deletion-only Tier-2.
KNOWN_LEAKS: dict[str, str] = {
    "packages/core/neurosphere_core/analytics/databricks/executor.py": "PRP-95",
    "packages/core/neurosphere_core/auth/scope/policy_admin.py": "PRP-87",
    "packages/core/neurosphere_core/catalog/lifecycle_delete.py": "PRP-87",
    "packages/core/neurosphere_core/clients/errors.py": "PRP-87",
    "packages/core/neurosphere_core/clients/factories.py": "PRP-87",
    "packages/core/neurosphere_core/copilot/models/approved_endpoint.py": "PRP-87",
    "packages/core/neurosphere_core/copilot/models/foundry_agent.py": "PRP-87",
    "packages/core/neurosphere_core/copilot/models/gating.py": "PRP-87",
    "packages/core/neurosphere_core/copilot/models/rest.py": "PRP-87",
    "packages/core/neurosphere_core/evaluation/endpoint_judge.py": "PRP-87",
    "packages/core/neurosphere_core/gateway/records.py": "PRP-87",
    "packages/core/neurosphere_core/interactions/blob_content.py": "PRP-87",
    "packages/core/neurosphere_core/interactions/policy_store.py": "PRP-87",
    "packages/core/neurosphere_core/ledger/lifecycle_delete.py": "PRP-87",
    "packages/core/neurosphere_core/lifecycle/archive_backend.py": "PRP-87",
    "packages/core/neurosphere_core/lifecycle/jobs.py": "PRP-87",
    "packages/core/neurosphere_core/observability/telemetry.py": "PRP-95",
    "packages/core/neurosphere_core/sources_status/repository.py": "PRP-87",
    "packages/core/neurosphere_core/stores/containers.py": "PRP-98",
    "services/api/neurosphere_api/deploy/scan/bootstrap.py": "PRP-87",
    "services/api/neurosphere_api/deploy/scan/graph.py": "PRP-87",
    "services/api/neurosphere_api/gateway/dependencies.py": "PRP-87",
    "services/api/neurosphere_api/ingest/publisher.py": "PRP-87",
    "services/api/neurosphere_api/interactions/export_storage.py": "PRP-87",
    "services/api/neurosphere_api/runtime/builders/admin_platform.py": "PRP-87",
    "services/api/neurosphere_api/runtime/builders/blob.py": "PRP-87",
    "services/api/neurosphere_api/runtime/builders/copilot.py": "PRP-87",
    "services/api/neurosphere_api/runtime/builders/data.py": "PRP-87",
    "services/api/neurosphere_api/runtime/builders/gateway.py": "PRP-87",
    "services/api/neurosphere_api/runtime/builders/interactions.py": "PRP-87",
    "services/api/neurosphere_api/runtime/builders/search.py": "PRP-87",
    "services/api/neurosphere_api/runtime/compose.py": "PRP-87",
    "services/api/neurosphere_api/sandbox/repository.py": "PRP-87",
    "services/docs-assistant/docs_assistant/model.py": "D-11 (no owning PRP yet)",
    "services/workers/neurosphere_workers/actions/apim.py": "PRP-88",
    "services/workers/neurosphere_workers/actions/deploy_http.py": "PRP-88",
    "services/workers/neurosphere_workers/actions/deploy_wiring.py": "PRP-88",
    "services/workers/neurosphere_workers/admin_platform/prices.py": "PRP-88",
    "services/workers/neurosphere_workers/archive/factory.py": "PRP-88",
    "services/workers/neurosphere_workers/archive/sink.py": "PRP-88",
    "services/workers/neurosphere_workers/detections/role.py": "PRP-88",
    "services/workers/neurosphere_workers/ingestion/consumer.py": "PRP-88",
    "services/workers/neurosphere_workers/ingestion/wiring.py": "PRP-88",
    "services/workers/neurosphere_workers/policy_eval/assembly.py": "PRP-88",
    "services/workers/neurosphere_workers/projections/outbox/stores.py": "PRP-88",
    "services/workers/neurosphere_workers/publication/records.py": "PRP-88",
    "services/workers/neurosphere_workers/quarantine/blob.py": "PRP-88",
    "services/workers/neurosphere_workers/runtime/checkpoint.py": "PRP-88",
    "services/workers/neurosphere_workers/runtime/factories.py": "PRP-88",
    "services/workers/neurosphere_workers/runtime/identity.py": "PRP-88",
    "services/workers/neurosphere_workers/runtime/search_wiring.py": "PRP-88",
    "services/workers/neurosphere_workers/sources_status/tick.py": "PRP-88",
}
# A literal, never len(KNOWN_LEAKS): a computed ceiling would let the dict grow.
# A PRP that deletes entries lowers this number by the same amount.
LEAK_CEILING: int = 52
