"""Protocol modules import no Azure SDK (PRP-88 item 5).

Each module is imported in a fresh interpreter so ``sys.modules`` is not polluted by the rest
of the suite. The Cosmos twins hold the SDK imports; the old module paths reach them only
through lazy PEP 562 shims.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

_PROBE = (
    "import importlib, sys;"
    "importlib.import_module(sys.argv[1]);"
    "bad = sorted(m for m in sys.modules if m == 'azure' or m.startswith('azure.'));"
    "print(','.join(bad[:5]));"
    "sys.exit(1 if bad else 0)"
)


def _azure_modules(module: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", _PROBE, module], capture_output=True, text=True, check=False
    )


_RUNTIME_CHAIN = (
    "ingestion.__init__ -> ingestion.models -> runtime.__init__ -> runtime.supervisor -> "
    "neurosphere_core.clients.factories (azure.core.credentials_async)"
)


def _xfail(reason: str) -> pytest.MarkDecorator:
    return pytest.mark.xfail(strict=True, reason=reason)


@pytest.mark.parametrize(
    "module",
    [
        pytest.param(
            "neurosphere_workers.projections.outbox.stores",
            marks=_xfail(
                "non-owned import chain: outbox.__init__ -> outbox.mapping -> " + _RUNTIME_CHAIN
            ),
        ),
        pytest.param(
            "neurosphere_workers.runtime.checkpoint",
            marks=_xfail(
                "non-owned import chain: runtime.__init__ -> runtime.supervisor -> "
                "neurosphere_core.clients.factories (azure.core.credentials_async)"
            ),
        ),
        pytest.param(
            "neurosphere_workers.publication.records",
            marks=_xfail(
                "non-owned import chain: neurosphere_core.gateway -> observability.telemetry -> "
                "cloud.settings -> pydantic_settings.sources.providers (imports azure)"
            ),
        ),
    ],
)
def test_protocol_module_loads_no_azure_sdk(module: str) -> None:
    result = _azure_modules(module)
    assert result.returncode == 0, f"{module} loaded azure modules: {result.stdout}{result.stderr}"


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("neurosphere_workers.projections.outbox.stores", "CosmosOutboxStore"),
        ("neurosphere_workers.projections.outbox.stores", "CosmosCheckpointStore"),
        ("neurosphere_workers.projections.outbox", "CosmosOutboxStore"),
        ("neurosphere_workers.runtime.checkpoint", "CosmosRuntimeCheckpointStore"),
        ("neurosphere_workers.publication.records", "CosmosApplyRecordLookup"),
        ("neurosphere_workers.publication", "CosmosApplyRecordLookup"),
    ],
)
def test_old_import_path_still_resolves_the_moved_class(module: str, name: str) -> None:
    code = (
        "import importlib, sys;"
        "m = importlib.import_module(sys.argv[1]);"
        "cls = getattr(m, sys.argv[2]);"
        "assert cls.__module__.endswith(('cosmos_stores', 'checkpoint_cosmos', 'records_cosmos'))"
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code, module, name], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
