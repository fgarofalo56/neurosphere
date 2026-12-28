"""Print ``NS_AUTH_OIDC_*`` settings from a saved discovery document. Offline: no network call.

    python -m neurosphere_core.auth.oidc.describe openid-configuration.json --profile keycloak

The API never reads a discovery document. An operator saves
``<issuer>/.well-known/openid-configuration`` once, reviews what this prints, fills in the
``<...>`` values and puts the result into the deployment's settings.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from functools import cache
from importlib.resources import files
from pathlib import Path
from typing import Any, Final

from neurosphere_core.auth.oidc.config import ENV_PREFIX

__all__ = ["PROFILES", "describe", "load_profile", "main"]

PROFILES: Final = ("keycloak", "cognito")
MAX_DOCUMENT_BYTES: Final = 256 * 1024


@cache
def load_profile(name: str) -> Mapping[str, Any]:
    """A claim-map preset: ``settings`` (setting name to value) and what of it is unverified."""
    if name not in PROFILES:
        raise ValueError(f"unknown profile; expected one of {', '.join(PROFILES)}")
    text = files("neurosphere_core.auth.oidc").joinpath("profiles", f"{name}.json").read_text()
    return json.loads(text)


def describe(document: Mapping[str, Any], profile: str | None = None) -> list[str]:
    """Setting lines for ``document``; raises ``ValueError`` when it cannot be used."""
    issuer, jwks_uri = document.get("issuer"), document.get("jwks_uri")
    if not isinstance(issuer, str) or not isinstance(jwks_uri, str):
        raise ValueError("the document has no issuer or no jwks_uri")
    algorithms = document.get("id_token_signing_alg_values_supported")
    if isinstance(algorithms, list) and "RS256" not in algorithms:
        raise ValueError("the issuer does not sign with RS256, the only accepted algorithm")
    preset = load_profile(profile) if profile else {"settings": {}, "unverified": []}
    settings: dict[str, str] = {
        "ISSUER": issuer,
        "JWKS_URI": jwks_uri,
        "TENANT_LABEL": "<tenant label, never changed after go-live>",
        "SUBJECT_CLAIM": "sub",
        **preset["settings"],
    }
    if settings.get("AUDIENCE_MODE") == "client_id":
        settings["CLIENT_IDS"] = "<client id>"
    else:
        settings["AUDIENCES"] = "<API audience>"
    lines = ["NS_AUTH_PROVIDER=oidc"]
    lines += [f"{ENV_PREFIX}{name}={value}" for name, value in settings.items()]
    lines += [f"# UNVERIFIED: {note}" for note in preset["unverified"]]
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print NS_AUTH_OIDC_* settings (offline).")
    parser.add_argument("document", type=Path, help="saved openid-configuration JSON")
    parser.add_argument("--profile", choices=PROFILES)
    args = parser.parse_args(argv)
    try:
        if args.document.stat().st_size > MAX_DOCUMENT_BYTES:
            raise ValueError("the document is too large")
        document = json.loads(args.document.read_text(encoding="utf-8"))
        if not isinstance(document, dict):
            raise ValueError("the document is not a JSON object")
        print("\n".join(describe(document, args.profile)))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
