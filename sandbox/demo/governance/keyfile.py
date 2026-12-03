"""Create the local interaction key file if it is absent (PRP-109 item 1, ``make north-star-up``).

    python -m sandbox.demo.governance.keyfile temp/north-star/interaction.key

The file is 32 random bytes with owner-only permissions: the format ``LocalFileKeyWrapper``
(PRP-102) reads, for ``kek_provider: local_development`` under ``NS_ENV=local``. An existing file
is left alone (rewriting it would orphan every interaction already encrypted under it). The
path must sit under ``temp/`` so the key can never land in a tracked folder. The key is never
printed.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Final

KEY_BYTES: Final = 32
_REPO: Final = Path(__file__).resolve().parents[3]


def ensure_key_file(path: Path, *, root: Path = _REPO) -> bool:
    """Create ``path`` with a fresh key. Returns True when it was created, False if it existed.

    Raises ``ValueError`` unless ``path`` is inside ``<root>/temp``.
    """
    resolved = (root / path).resolve() if not path.is_absolute() else path.resolve()
    if not resolved.is_relative_to((root / "temp").resolve()):
        raise ValueError("the key file must live under temp/")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(resolved, flags, 0o600)
    except FileExistsError:
        return False
    try:
        os.write(fd, os.urandom(KEY_BYTES))
    finally:
        os.close(fd)
    return True


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print(
            "usage: python -m sandbox.demo.governance.keyfile <path under temp/>", file=sys.stderr
        )
        return 1
    try:
        created = ensure_key_file(Path(args[0]))
    except (ValueError, OSError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print("created the local interaction key file" if created else "the key file already exists")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
