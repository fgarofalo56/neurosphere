"""Check, apply or extend the PostgreSQL schema.

``python -m neurosphere_adapters_postgres.schema [--check | --apply | --generate NAME]``

``--check`` (the default) is offline: it compares ``CONTAINERS`` with the checked-in migrations and
exits 1 on drift. ``--apply`` connects with ``NS_ENV`` and ``NS_POSTGRES_*`` and applies what is
missing; running it again changes nothing. ``--generate`` writes the next migration when
``CONTAINERS`` gained an entry.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from typing import cast

from neurosphere_core.cloud import Settings, load_settings
from neurosphere_core.errors import NeuroSphereError
from neurosphere_core.platform.ports.tokens import TokenProvider
from neurosphere_core.platform.registry import BackendContext, BackendRegistry, PortName

from neurosphere_adapters_postgres.pool import PgDatabase
from neurosphere_adapters_postgres.schema.live import apply_migrations, verify_schema
from neurosphere_adapters_postgres.schema.migrations import generate_next, offline_drift
from neurosphere_adapters_postgres.settings import load_postgres_settings

_PROG = "python -m neurosphere_adapters_postgres.schema"


def _check() -> int:
    problems = offline_drift()
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(f"schema drift; for a new container run {_PROG} --generate NAME", file=sys.stderr)
        return 1
    print("schema: migrations match the declared containers")
    return 0


def _sign_in(settings: Settings) -> TokenProvider | None:
    """The platform's database sign-in, as the API and the workers use it."""
    registry = BackendRegistry()
    registry.load_entry_points()
    backends = registry.for_target(settings.platform)
    if not backends.supports(PortName.token_provider):
        return None  # ``PgDatabase`` refuses with ``postgres_auth_missing``
    context = BackendContext(
        settings=settings, platform_profile=settings.platform_profile, environ=os.environ
    )
    return cast(TokenProvider, backends.create(PortName.token_provider, context))


async def _apply() -> int:
    settings = load_settings()
    postgres = load_postgres_settings(settings.env)
    provider = _sign_in(settings) if postgres.auth == "token" else None
    db = PgDatabase(postgres, token_provider=provider)
    try:
        applied = await apply_migrations(db)
        await verify_schema(db)
    finally:
        await db.close()
        if provider is not None:
            await provider.close()
    print(f"schema: applied {len(applied)} migration(s)" if applied else "schema: up to date")
    return 0


def _generate(name: str) -> int:
    path = generate_next(name)
    print("schema: nothing to generate" if path is None else f"wrote {path.name}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=_PROG)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="offline drift check (the default)")
    mode.add_argument("--apply", action="store_true", help="apply the missing migrations")
    mode.add_argument("--generate", metavar="NAME", help="write the next migration file")
    args = parser.parse_args(argv)
    try:
        if args.apply:
            return asyncio.run(_apply())
        if args.generate is not None:
            return _generate(args.generate)
        return _check()
    except NeuroSphereError as exc:
        print(f"schema: {exc} [{exc.reason or exc.code}]", file=sys.stderr)
        for issue in exc.errors or ():
            print(f"  {issue.pointer}: {issue.detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
