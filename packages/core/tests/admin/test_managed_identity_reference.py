"""A managed identity reference may omit the client id: the system-assigned identity (#733)."""

from __future__ import annotations

import pytest
from neurosphere_core.admin.connectors.references import (
    ManagedIdentityRef,
    check_credential_reference,
    parse_credential_reference,
)
from neurosphere_core.cloud import CloudName
from neurosphere_core.errors import InvalidSchemaError


@pytest.mark.parametrize("cloud", [CloudName.COMMERCIAL, CloudName.GOVERNMENT])
def test_a_reference_without_a_client_id_is_accepted(cloud: CloudName) -> None:
    node = {"kind": "managed_identity"}
    assert check_credential_reference(node, cloud).managed_identity_client_id is None
    parsed = parse_credential_reference(node, cloud=cloud)
    assert isinstance(parsed, ManagedIdentityRef) and parsed.client_id is None


def test_a_managed_identity_still_carries_no_other_member() -> None:
    node = {"kind": "managed_identity", "secret_uri": "https://kv-a.vault.azure.net/secrets/s"}
    with pytest.raises(InvalidSchemaError):
        check_credential_reference(node, CloudName.COMMERCIAL)
    with pytest.raises(InvalidSchemaError):
        parse_credential_reference(node, cloud=CloudName.COMMERCIAL)
