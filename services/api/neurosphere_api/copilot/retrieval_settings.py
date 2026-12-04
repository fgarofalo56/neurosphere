"""Settings of the ``search_docs`` retrieval sources (PRP-80 item 4).

``NS_COPILOT_DOCS_DIR`` names the built docs site directory; unset or blank leaves the
``product_docs`` source unconfigured (reported by the tool, never a startup failure).
``NS_COPILOT_DOCS_BASE_URL`` is the public site root the citation links point at. It must be
``https://`` (``http://`` only for localhost or 127.0.0.1); anything else falls back to the default
and a reason code is logged. Neither name contains KEY, SECRET or PASSWORD.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

from neurosphere_core.observability import get_logger

__all__ = [
    "DEFAULT_DOCS_BASE_URL",
    "DOCS_BASE_URL_ENV",
    "DOCS_DIR_ENV",
    "CopilotRetrievalSettings",
]

DOCS_DIR_ENV: Final = "NS_COPILOT_DOCS_DIR"
DOCS_BASE_URL_ENV: Final = "NS_COPILOT_DOCS_BASE_URL"
DEFAULT_DOCS_BASE_URL: Final = "https://fgarofalo56.github.io/neurosphere/"
_LOCAL_HOSTS: Final = frozenset({"localhost", "127.0.0.1"})

_LOG = get_logger("neurosphere_api.copilot.retrieval_settings")


def _acceptable_base_url(value: str) -> bool:
    try:
        parts = urlsplit(value)
        host = parts.hostname
    except ValueError:
        return False
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        return False
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and host in _LOCAL_HOSTS


def _merged(environs: Iterable[Mapping[str, str]], name: str) -> str | None:
    """The last non-blank value across the mappings (later mappings win)."""
    found: str | None = None
    for environ in environs:
        value = environ.get(name)
        if value is not None and value.strip():
            found = value.strip()
    return found


@dataclass(frozen=True, slots=True)
class CopilotRetrievalSettings:
    docs_dir: str | None = None
    docs_base_url: str = DEFAULT_DOCS_BASE_URL

    @classmethod
    def from_environs(cls, environs: Iterable[Mapping[str, str]]) -> CopilotRetrievalSettings:
        """Read from the merged mappings (``os.environ`` first, then ``ctx.environ``)."""
        mappings = tuple(environs)
        base = _merged(mappings, DOCS_BASE_URL_ENV) or DEFAULT_DOCS_BASE_URL
        if not _acceptable_base_url(base):
            _LOG.warning(
                "docs base url rejected, using the default",
                extra={"reason": "docs_base_url_invalid"},
            )
            base = DEFAULT_DOCS_BASE_URL
        return cls(docs_dir=_merged(mappings, DOCS_DIR_ENV), docs_base_url=base)
