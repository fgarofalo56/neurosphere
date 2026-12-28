"""PostgreSQL implementations of the worker-owned store Protocols (PRP-90).

They live here because ``neurosphere_adapters_postgres`` must not import the workers, whose
models they return. No driver is imported: every statement goes through the adapter package.
``neurosphere_adapters_postgres.registry.dataplane`` loads :mod:`ports` by name.
"""
