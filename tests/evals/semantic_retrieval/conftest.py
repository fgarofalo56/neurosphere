"""Put this folder on ``sys.path`` so ``semantic_eval_runner`` imports by name (no ``__init__``)."""

from __future__ import annotations

import sys
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
