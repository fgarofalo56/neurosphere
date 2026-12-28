"""The regions a host name may be built from. A region outside these lists is refused.

AWS: the 34 commercial regions of
https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html (read 2026-12-21)
and ``sa-west-1``, which only the service endpoint tables list (for example
https://docs.aws.amazon.com/general/latest/gr/asm.html). GovCloud and China are separate partitions
and are not listed: Government is Azure-only.

Google hosts carry no region here; the list bounds the location of a Cloud KMS key: the regions of
https://docs.cloud.google.com/compute/docs/regions-zones (read 2026-12-21), ``global`` and the
multi-regions ``us``, ``europe`` and ``asia``.
"""

from __future__ import annotations

from typing import Final

__all__ = ["AWS_REGIONS", "GOOGLE_KEY_LOCATIONS"]

AWS_REGIONS: Final = frozenset(
    (
        "us-east-1 us-east-2 us-west-1 us-west-2 af-south-1 ap-east-1 ap-south-2 ap-southeast-3 "
        "ap-southeast-5 ap-southeast-4 ap-south-1 ap-southeast-6 ap-northeast-3 ap-northeast-2 "
        "ap-southeast-1 ap-southeast-2 ap-east-2 ap-southeast-7 ap-northeast-1 ca-central-1 "
        "ca-west-1 eu-central-1 eu-west-1 eu-west-2 eu-south-1 eu-west-3 eu-south-2 eu-north-1 "
        "eu-central-2 il-central-1 mx-central-1 me-south-1 me-central-1 sa-east-1 "
        "sa-west-1"
    ).split()
)

GOOGLE_KEY_LOCATIONS: Final = frozenset(
    (
        "global us europe asia "
        "africa-south1 asia-east1 asia-east2 asia-northeast1 asia-northeast2 asia-northeast3 "
        "asia-south1 asia-south2 asia-southeast1 asia-southeast2 asia-southeast3 "
        "australia-southeast1 australia-southeast2 europe-central2 europe-north1 europe-north2 "
        "europe-southwest1 europe-west1 europe-west2 europe-west3 europe-west4 europe-west6 "
        "europe-west8 europe-west9 europe-west10 europe-west12 me-central1 me-central2 me-west1 "
        "northamerica-northeast1 northamerica-northeast2 northamerica-south1 southamerica-east1 "
        "southamerica-west1 us-central1 us-east1 us-east4 us-east5 us-south1 us-west1 us-west2 "
        "us-west3 us-west4"
    ).split()
)
