"""Governance enforcement policy template (PRP-112 item 3): ``templates/gov-model-allow.xml``.

One policy fragment: a ``choose`` whose single ``when`` answers ``403`` through
``return-response`` when the request's deployment is not on the allowed list. The deployment is
the ``deployment-id`` template path parameter (Azure OpenAI route) or, when no such parameter
matched, the body ``model`` field (v1 route), read with ``preserveContent: true`` so the body
stays available to later fragments and the backend. A request naming no deployment is refused.
Every fact here is from ``ENFORCEMENT-VERIFICATION.md`` (Microsoft Learn, 2026-12-17).

The only rendered input is the allowed deployment list: names that each match
``^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`` (no quote, backslash or whitespace can reach the C# string
literals) and are escaped again for the single-quoted XML attribute. A separate module from
``policies/__init__`` so the PRP-34 template inventory stays as it is.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from importlib.resources import files
from typing import Final
from xml.sax.saxutils import escape

__all__ = [
    "GOV_TEMPLATE_NAMES",
    "MAX_ALLOWED_DEPLOYMENTS",
    "load_gov_template",
    "render_model_allow_fragment",
]

GOV_TEMPLATE_NAMES: Final = ("gov-model-allow.xml",)
MAX_ALLOWED_DEPLOYMENTS: Final = 64
_PLACEHOLDER = re.compile(r"\[\[([a-z_]+)\]\]")
_DEPLOYMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SQ_ESCAPES: Final = {"'": "&apos;"}


def load_gov_template(name: str) -> str:
    if name not in GOV_TEMPLATE_NAMES:
        raise ValueError("unknown governance policy template")
    return files(__package__).joinpath("templates", name).read_text(encoding="utf-8")


def render_model_allow_fragment(deployments: Sequence[str]) -> str:
    """The allow-list fragment for ``deployments`` (sorted, de-duplicated, 1 to 64 names)."""
    names = sorted(set(deployments))
    if not names or len(names) > MAX_ALLOWED_DEPLOYMENTS:
        raise ValueError("between 1 and 64 allowed deployments")
    for name in names:
        if not _DEPLOYMENT.fullmatch(name):
            raise ValueError("invalid deployment name")
    literal = ", ".join(f'"{name}"' for name in names)
    values = {"allowed_deployments": escape(literal, _SQ_ESCAPES)}
    text = load_gov_template("gov-model-allow.xml")

    def sub(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise ValueError(f"placeholder {key} has no value")
        return values[key]

    out = _PLACEHOLDER.sub(sub, text)
    if _PLACEHOLDER.search(out):
        raise ValueError("unfilled placeholder")
    return out
