"""Print the principal id of a person, for an administrator who adds their first row (#730).

    python -m neurosphere_api.admin.identity.principal_id <Entra object id or OIDC subject>

Run it where the API runs: it reads the deployment's own settings, so the id equals the one the
API derives when that person signs in. It opens no store and no network connection, and it grants
nothing. The admin routes take only this id, never an object id, a subject or a name.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from neurosphere_core.auth.jwt.config import normalize_tenant_id
from neurosphere_core.auth.oidc import is_usable_subject, load_oidc_config
from neurosphere_core.auth.scope import PrincipalPseudonymizer
from neurosphere_core.cloud import Settings, load_settings
from neurosphere_core.errors import InvalidSchemaError
from pydantic import ValidationError

from neurosphere_api.runtime.pseudonym import resolve_pseudonym_key
from neurosphere_api.runtime.settings import AuthSettings

__all__ = ["main", "person_principal_id"]


def _refused(reason: str) -> InvalidSchemaError:
    return InvalidSchemaError("the principal id cannot be derived", reason=reason)


def person_principal_id(settings: Settings, auth: AuthSettings, subject: str) -> str:
    """The canonical id of the person ``subject`` on this deployment. Raises ``invalid_schema``."""
    customer = auth.resolved_customer_id(settings.env)
    if customer is None:
        raise _refused("customer_id_missing")
    if auth.provider == "oidc":
        tenant = load_oidc_config(settings).tenant_label
        if not is_usable_subject(subject):
            raise _refused("subject_invalid")
    else:
        try:
            tenant = normalize_tenant_id(auth.tenant_id or "")
        except ValueError:
            raise _refused("tenant_id_invalid") from None
        try:
            subject = normalize_tenant_id(subject)  # the same GUID form an ``oid`` claim has
        except ValueError:
            raise _refused("object_id_invalid") from None
    key = resolve_pseudonym_key(auth, env=settings.env)
    return PrincipalPseudonymizer(key).principal_id(
        cloud=settings.cloud_profile.cloud,
        customer_id=customer,
        tenant_id=tenant,
        object_id=subject,
        kind="user",
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print a person's NeuroSphere principal id.")
    parser.add_argument("subject", help="Entra object id, or the subject claim on OIDC")
    args = parser.parse_args(argv)
    try:
        principal_id = person_principal_id(load_settings(), AuthSettings(), args.subject)
    except InvalidSchemaError as exc:
        print(f"error: {exc.reason or 'configuration_invalid'}", file=sys.stderr)
        return 1
    except ValidationError:
        print("error: auth_settings_invalid", file=sys.stderr)
        return 1
    print(principal_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
