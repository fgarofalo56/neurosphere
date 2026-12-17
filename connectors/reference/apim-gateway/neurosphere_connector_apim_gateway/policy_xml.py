"""Edit ``include-fragment`` lines in a policy document read back from the gateway (PRP-112).

Governance enforcement adds one ``<include-fragment fragment-id="ns-gov-..."/>`` to the inbound
section of a NeuroSphere-owned grant product policy, right after ``<base />``, and removes it
again; a grant re-plan keeps any governance include it finds. Only ``include-fragment`` elements
whose id is a governance fragment id (``ns-gov-`` + 12 hex) are ever added or removed; nothing
else in the document is touched. The text is our own policy XML read back from the customer's
gateway, bounded in size and refused when it carries a DTD, so no entity expands. Serialisation
may re-quote attributes; callers compare policies after C14N (``compare.normalize_xml``), which
ignores that.
"""

from __future__ import annotations

import re
from typing import Final
from xml.etree.ElementTree import (
    Element,
    ParseError,
    TreeBuilder,
    XMLParser,
    tostring,
)

from neurosphere_core.errors import InvalidSchemaError

__all__ = [
    "GOV_FRAGMENT_PATTERN",
    "gov_includes",
    "with_gov_include",
    "with_gov_includes",
    "without_gov_include",
]

GOV_FRAGMENT_PATTERN: Final = r"^ns-gov-[0-9a-f]{12}$"
_GOV: Final = re.compile(GOV_FRAGMENT_PATTERN)
_INCLUDE: Final = "include-fragment"
# APIM caps a policy document well below this; anything longer is not ours to edit.
MAX_POLICY_CHARS: Final = 256 * 1024


def _parse(xml: str) -> Element:
    upper = xml.upper()
    if len(xml) > MAX_POLICY_CHARS or "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise InvalidSchemaError("not a policy document", reason="policy_unreadable")
    # Bounded, DTD-free text: expat expands no entity.
    parser = XMLParser(target=TreeBuilder(insert_comments=True))  # noqa: S314
    try:
        parser.feed(xml)
        root = parser.close()
    except ParseError as exc:
        raise InvalidSchemaError(
            "the product policy is not well-formed XML", reason="policy_unreadable"
        ) from exc
    if root.tag != "policies":
        raise InvalidSchemaError("not a policy document", reason="policy_unreadable")
    return root


def _inbound(root: Element) -> Element:
    inbound = root.find("inbound")
    if inbound is None:
        raise InvalidSchemaError("the policy has no inbound section", reason="policy_unreadable")
    return inbound


def _check(fragment_id: str) -> None:
    if not _GOV.fullmatch(fragment_id):
        raise ValueError("not a governance fragment id")


def gov_includes(xml: str) -> list[str]:
    """Governance fragment ids the inbound section includes, in document order."""
    out: list[str] = []
    for child in _inbound(_parse(xml)):
        fragment = child.get("fragment-id", "")
        if child.tag == _INCLUDE and _GOV.fullmatch(fragment):
            out.append(fragment)
    return out


def with_gov_includes(xml: str, fragment_ids: list[str]) -> str:
    """``xml`` with each governance include present once, after ``<base />`` (idempotent)."""
    for fragment_id in fragment_ids:
        _check(fragment_id)
    root = _parse(xml)
    inbound = _inbound(root)
    present = {c.get("fragment-id") for c in inbound if c.tag == _INCLUDE and c.get("fragment-id")}
    missing = [f for f in fragment_ids if f not in present]
    if not missing:
        return xml
    children = list(inbound)
    at = next((i + 1 for i, c in enumerate(children) if c.tag == "base"), 0)
    for offset, fragment_id in enumerate(missing):
        include = Element(_INCLUDE, {"fragment-id": fragment_id})
        inbound.insert(at + offset, include)
    return tostring(root, encoding="unicode")


def with_gov_include(xml: str, fragment_id: str) -> str:
    return with_gov_includes(xml, [fragment_id])


def without_gov_include(xml: str, fragment_id: str) -> str:
    """``xml`` without the include of ``fragment_id`` (unchanged when it is absent)."""
    _check(fragment_id)
    root = _parse(xml)
    inbound = _inbound(root)
    found = [c for c in inbound if c.tag == _INCLUDE and c.get("fragment-id") == fragment_id]
    if not found:
        return xml
    for child in found:
        inbound.remove(child)
    return tostring(root, encoding="unicode")
