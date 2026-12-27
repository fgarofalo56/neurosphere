"""PRP-92 item 5: the ``ObjectStore`` conformance cases on GCS (fake-gcs-server at 127.0.0.1:29443).

The cases are in ``store_support.py``, the same for S3 and GCS. Without the store they skip,
unless ``NS_PORTABLE_GCS_REQUIRED=1``. The store is an emulator, so atomicity on real Cloud
Storage is not proven here.
"""

from __future__ import annotations

import pytest
from store_support import CASES, GCS, run_case

pytestmark = pytest.mark.portable


@pytest.mark.parametrize("name", sorted(CASES))
async def test_gcs_object_store(name: str) -> None:
    await run_case(GCS, name)
