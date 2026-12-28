"""Puts the cloudauth package's test support (fakes and recorded shapes) on the path."""

import sys
from pathlib import Path

_SUPPORT = Path(__file__).resolve().parents[3] / "packages" / "adapters-cloudauth" / "tests"
if str(_SUPPORT) not in sys.path:
    sys.path.append(str(_SUPPORT))
