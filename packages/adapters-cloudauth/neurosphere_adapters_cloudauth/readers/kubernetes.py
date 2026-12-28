"""A key of a Kubernetes Secret mounted as a volume at ``<mount root>/<secret name>/<key>``.

The kubelet writes the values to a dated directory, points ``..data`` at it and makes each key a
link into ``..data``, so links are followed and the real path is checked: it must be a regular file
inside that Secret's own directory. An updated Secret appears after the kubelet's next sync; a
volume mounted with ``subPath`` is never updated
(https://kubernetes.io/docs/concepts/configuration/secret/).

The value is the file's exact text, a trailing newline included.
"""

from __future__ import annotations

import asyncio
import os
import stat
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from neurosphere_core.admin.connectors.references import KubernetesSecretRef, ParsedReference
from pydantic import SecretStr

from neurosphere_adapters_cloudauth.errors import REFERENCE_INVALID, SecretReaderUnavailableError
from neurosphere_adapters_cloudauth.readers.base import (
    MAX_SECRET_BYTES,
    SingleKindReader,
    usable_value,
)

__all__ = ["KubernetesSecretFileReader"]

# Never follow a link swapped in after the check, never wait for the writer of a pipe.
_FLAGS: Final = (
    os.O_RDONLY
    | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_NONBLOCK", 0)
    | getattr(os, "O_BINARY", 0)
)


def _read_file(path: Path) -> str:
    handle = os.open(path, _FLAGS)
    with os.fdopen(handle, "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise ValueError("not a regular file")
        raw = file.read(MAX_SECRET_BYTES + 1)
    if len(raw) > MAX_SECRET_BYTES:
        raise ValueError("too large")
    return raw.decode("utf-8")


class KubernetesSecretFileReader(SingleKindReader):
    kind = "kubernetes_secret"

    def __init__(self, mount_roots: Sequence[str | Path]) -> None:
        self._roots = tuple(Path(root) for root in mount_roots)

    def allowed(self, parsed: ParsedReference) -> bool:
        return isinstance(parsed, KubernetesSecretRef) and bool(self._roots)

    def _locate(self, name: str, key: str) -> Path:
        for root in self._roots:
            if not (root / name).is_dir():
                continue
            directory = root.resolve(strict=True) / name
            target = (directory / key).resolve(strict=True)
            # The directory itself may not be a link, and the file may not leave it.
            if directory.resolve(strict=True) != directory or directory not in target.parents:
                raise SecretReaderUnavailableError(REFERENCE_INVALID)
            if not stat.S_ISREG(target.stat().st_mode):
                raise SecretReaderUnavailableError(REFERENCE_INVALID)
            return target
        raise ValueError("no such secret is mounted")

    def _load(self, name: str, key: str) -> SecretStr:
        return usable_value(_read_file(self._locate(name, key)))

    async def fetch(self, parsed: ParsedReference) -> SecretStr:
        assert isinstance(parsed, KubernetesSecretRef)
        return await asyncio.to_thread(self._load, parsed.name, parsed.key)
