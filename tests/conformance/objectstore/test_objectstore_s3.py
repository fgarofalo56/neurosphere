"""PRP-92 item 5: the ``ObjectStore`` conformance cases on S3 (SeaweedFS at 127.0.0.1:29000).

The cases are in ``store_support.py``, the same for S3 and GCS. Without the store they skip,
unless ``NS_PORTABLE_S3_REQUIRED=1``.
"""

from __future__ import annotations

import pytest
from store_support import CASES, S3, run_case

pytestmark = pytest.mark.portable


@pytest.mark.parametrize("name", sorted(CASES))
async def test_s3_object_store(name: str) -> None:
    await run_case(S3, name)
