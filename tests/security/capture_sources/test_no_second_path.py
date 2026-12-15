"""PRP-111: one capture path. Only ``CapturePipeline`` writes interaction content.

Proved statically over every first-party production package (API, workers, core, contracts, the
agent SDK, the connectors) and the repo scripts:

1. ``InteractionStore.put`` takes ``capture_retention_days`` as a keyword-only argument, so every
   call to it names that keyword: the only such call is in ``CapturePipeline``.
2. The content backend (``.content.put``) and the index (``.index.create``/``.replace``) are
   written only by the store itself, by ``CapturePipeline`` (its failure record) and by the
   lifecycle backend, which only clears the content reference of a record whose blob it deleted.
3. The three capture sources (the ingest edge, the agent SDK, the Azure Monitor connector and the
   worker's ingestion and gateway poller) reach no store, content backend or index module and
   import none of their write-capable classes, also through lazy imports: their only way to
   storage is ``neurosphere_core.interactions.capture`` (the pipeline) or the package facade.
"""

from __future__ import annotations

import ast
from typing import Final

from . import source_graph as sg

PIPELINE: Final = ("neurosphere_core.interactions.capture", "CapturePipeline")
STORE: Final = ("neurosphere_core.interactions.store", "EncryptedInteractionStore")
#: ``redact_subject``: deletes the blob, then clears ``principal_id`` and ``content_ref``.
LIFECYCLE: Final = ("neurosphere_core.interactions.lifecycle_delete", "InteractionLifecycleBackend")
#: Modules whose code can write content, a content blob or an index record.
WRITE_MODULES: Final = frozenset(
    {
        "neurosphere_core.interactions.store",
        "neurosphere_core.interactions.blob_content",
        "neurosphere_core.interactions.cosmos_index",
        "neurosphere_core.interactions.lifecycle_delete",
    }
)
#: Classes that write content or index records (imported by name through the facade or directly).
WRITE_NAMES: Final = frozenset(
    {
        "InteractionStore",
        "EncryptedInteractionStore",
        "InMemoryInteractionStore",
        "CaptureStore",
        "ContentBackend",
        "BlobInteractionContent",
        "InMemoryInteractionContent",
        "IndexBackend",
        "CosmosInteractionIndex",
        "InMemoryInteractionIndex",
        "InteractionLifecycleBackend",
    }
)
#: The modules that carry content from a source to the edge pipeline.
SOURCE_PACKAGES: Final = (
    "neurosphere_api.ingest",
    "neurosphere_agent",
    "neurosphere_connector_azure_monitor",
    "neurosphere_workers.ingestion",
)
#: The pipeline and the package facade: reaching them is the one allowed way to storage. The
#: router registry and the worker role factories are composition roots that import every feature
#: (readers and lifecycle included); a source reaching them gains no store of its own, and every
#: write call anywhere is pinned by the call scans above.
BARRIERS: Final = (
    "neurosphere_core.interactions",
    "neurosphere_core.interactions.capture",
    "neurosphere_api.routers",
    "neurosphere_workers.runtime.factories",
)
_RECEIVERS: Final = frozenset(
    {"content", "_content", "content_backend", "index", "_index", "index_backend"}
)
_WRITES: Final = frozenset({"put", "create", "replace", "upsert"})
_KEYWORD: Final = "capture_retention_days"


def _all_modules() -> list[str]:
    packages = sg.first_party_packages()
    # Non-vacuity: every package this suite reasons about was found and resolves to source.
    expected = {
        "neurosphere_api",
        "neurosphere_workers",
        "neurosphere_core",
        "neurosphere_agent",
        "neurosphere_connector_azure_monitor",
    }
    missing = expected - set(packages)
    assert missing == set()
    return [m for package in packages for m in sg.package_modules(package)]


def _script_trees() -> list[tuple[str, ast.Module]]:
    root = sg.REPO_ROOT / "scripts"
    out: list[tuple[str, ast.Module]] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(sg.REPO_ROOT).as_posix()
        out.append((rel, ast.parse(path.read_text(encoding="utf-8"), filename=rel)))
    return out


def test_only_the_pipeline_calls_interaction_store_put() -> None:
    callers: set[tuple[str, str]] = set()
    for module in _all_modules():
        for call, site in sg.call_sites(module):
            if any(keyword.arg == _KEYWORD for keyword in call.keywords):
                callers.add((site.module, site.owner))
    assert callers == {PIPELINE}

    for rel, tree in _script_trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                named = [k.arg for k in node.keywords if k.arg == _KEYWORD]
                assert named == [], rel


def test_content_blobs_and_index_records_are_written_only_behind_the_pipeline() -> None:
    writers: dict[tuple[str, str], set[str]] = {}
    for module in _all_modules():
        for call, site in sg.call_sites(module):
            func = call.func
            if not isinstance(func, ast.Attribute) or func.attr not in _WRITES:
                continue
            if sg.receiver_tail(call) in _RECEIVERS:
                writers.setdefault((site.module, site.owner), set()).add(func.attr)
    assert writers == {
        STORE: {"put", "create"},  # inside ``put``: the blob, then the index document
        PIPELINE: {"create", "replace"},  # the content-free failure record
        LIFECYCLE: {"replace"},  # a purged record without its content reference
    }


def test_the_lifecycle_write_only_clears_content() -> None:
    """The one index write outside store and pipeline sets the content reference to ``None``."""
    tree = sg.parse(LIFECYCLE[0])
    assert tree is not None
    (method,) = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
        and any(
            isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "replace"
            for call in ast.walk(node)
        )
    ]
    source = ast.unparse(method)
    assert method.name == "redact_subject"
    assert "body['content_ref'] = None" in source
    assert "self._delete_blob(record)" in source


def test_capture_sources_have_no_path_to_storage_but_the_pipeline() -> None:
    # ``__main__`` modules are process entry points that compose a whole worker role, not sources.
    roots = [
        m
        for package in SOURCE_PACKAGES
        for m in sg.package_modules(package)
        if not m.endswith(".__main__")
    ]
    assert len(roots) > len(SOURCE_PACKAGES)  # non-vacuity: real modules, not just packages

    reached = sg.closure(roots, barriers=BARRIERS)
    hits = sorted(WRITE_MODULES & reached.reached.keys())
    assert hits == [], [reached.path_to(name) for name in hits]

    named: list[str] = []
    expanded = [
        m
        for m in reached.reached
        if m not in BARRIERS and not sg.is_under(m, ["neurosphere_core.interactions"])
    ]
    assert len(expanded) > len(roots)
    for module in expanded:
        for target, alias in sg.import_froms(module):
            if alias in WRITE_NAMES and sg.is_under(target, ["neurosphere_core.interactions"]):
                named.append(f"{module} imports {alias}")
    assert named == []


def test_the_edge_hands_content_to_the_pipeline_only() -> None:
    """The ingest edge's capture adapter calls ``CapturePipeline.capture`` and nothing that
    writes; the ingest service reaches content only through that adapter."""
    sites = list(sg.call_sites("neurosphere_api.ingest.capture"))
    assert "self._pipeline.capture" in {site.callee for _call, site in sites}
    writes = [
        site.callee
        for call, site in sites
        if isinstance(call.func, ast.Attribute)
        and call.func.attr in _WRITES
        and (sg.receiver_tail(call) or "").lstrip("_") in {"store", "content", "index", "pipeline"}
    ]
    assert writes == []
    service_imports = {alias for target, alias in sg.import_froms("neurosphere_api.ingest.service")}
    assert "CapturePipeline" not in service_imports
    assert service_imports.isdisjoint(WRITE_NAMES)


def _lazy_imports(module: str) -> set[str]:
    """First-party modules imported inside a function of ``module``."""
    tree = sg.parse(module)
    found: set[str] = set()
    for node in ast.walk(tree) if tree is not None else ():
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.ImportFrom)
                    and not inner.level
                    and (inner.module or "").startswith("neurosphere_")
                ):
                    found.add(inner.module or "")
    return found


def test_the_graph_sees_lazy_imports() -> None:
    """Guard against a blind scanner: a function-level import is an edge of the graph too."""
    checked = 0
    for module in sg.package_modules("neurosphere_api"):
        lazy = {m for m in _lazy_imports(module) if sg.module_file(m) is not None}
        if lazy:
            missing = lazy - sg.imports_of(module) - {module}
            assert missing == set(), module
            checked += 1
    assert checked > 0
