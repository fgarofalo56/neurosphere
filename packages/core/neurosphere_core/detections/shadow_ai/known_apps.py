"""The known AI application list (PRP-126 item 2).

A product-maintained, dated YAML file ships in the ``entra_shadow_ai`` connector package. Every
shipped entry names the application id as the vendor documents it, the source page it was read
from and the date it was retrieved; the loader refuses an entry without them, so the list cannot
quietly grow undocumented ids. Customers add (``key=application id``) and exclude (key or
application id) entries through connector settings; customer additions carry origin
``customer`` and no source page.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Final, Literal
from urllib.parse import urlsplit

import yaml

from neurosphere_core.detections.shadow_ai.codec import APP_KEY, normalise_app_id

__all__ = [
    "MAX_ADDITIONS",
    "MAX_EXCLUSIONS",
    "KnownAiApp",
    "KnownAiApps",
    "KnownAppsError",
    "parse_additions",
    "parse_exclusions",
]

MAX_ADDITIONS: Final = 20
MAX_EXCLUSIONS: Final = 50
_MAX_SHIPPED: Final = 200
_CATEGORY_CHARS: Final = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")


class KnownAppsError(ValueError):
    """The list or a setting is malformed. Fixed messages only (no entry text is echoed)."""


@dataclass(frozen=True, slots=True)
class KnownAiApp:
    key: str
    name: str
    app_id: str
    category: str
    origin: Literal["shipped", "customer"] = "shipped"
    source_url: str | None = None
    retrieved: date | None = None


def _date(raw: object) -> date | None:
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw.strip())
        except ValueError:
            return None
    return None


def _source(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    parts = urlsplit(raw.strip())
    return raw.strip() if parts.scheme == "https" and parts.hostname else None


def _entry(raw: object) -> KnownAiApp:
    if not isinstance(raw, Mapping):
        raise KnownAppsError("known app entry must be a mapping")
    item: Mapping[str, Any] = raw  # pyright: ignore[reportUnknownVariableType]
    key, name, category = item.get("key"), item.get("name"), item.get("category")
    app_id = normalise_app_id(item.get("app_id"))
    source, retrieved = _source(item.get("source_url")), _date(item.get("retrieved"))
    if source is None or retrieved is None:
        raise KnownAppsError("known app entry needs an https source_url and a retrieved date")
    if not isinstance(key, str) or not APP_KEY.fullmatch(key):
        raise KnownAppsError("known app key is invalid")
    if app_id is None:
        raise KnownAppsError("known app id is not a GUID")
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise KnownAppsError("known app name is invalid")
    if not isinstance(category, str) or not category or not set(category) <= _CATEGORY_CHARS:
        raise KnownAppsError("known app category is invalid")
    return KnownAiApp(key, name.strip(), app_id, category, "shipped", source, retrieved)


def parse_additions(raw: object) -> tuple[KnownAiApp, ...]:
    """Customer additions ``key=application id`` (comma separated, at most 20)."""
    if raw is None or raw == "":
        return ()
    if not isinstance(raw, str):
        raise KnownAppsError("known app additions must be a string")
    out: list[KnownAiApp] = []
    for part in (p.strip() for p in raw.split(",")):
        if not part:
            continue
        key, sep, value = part.partition("=")
        app_id = normalise_app_id(value)
        if not sep or not APP_KEY.fullmatch(key.strip()) or app_id is None:
            raise KnownAppsError("known app addition must be key=application id")
        out.append(KnownAiApp(key.strip(), key.strip(), app_id, "customer-added", "customer"))
    if len(out) > MAX_ADDITIONS:
        raise KnownAppsError("too many known app additions")
    return tuple(out)


def parse_exclusions(raw: object) -> frozenset[str]:
    """Customer exclusions: keys or application ids (comma separated, at most 50)."""
    if raw is None or raw == "":
        return frozenset()
    if not isinstance(raw, str):
        raise KnownAppsError("known app exclusions must be a string")
    out: set[str] = set()
    for part in (p.strip().lower() for p in raw.split(",")):
        if not part:
            continue
        app_id = normalise_app_id(part)
        if app_id is None and not APP_KEY.fullmatch(part):
            raise KnownAppsError("known app exclusion must be a key or an application id")
        out.add(app_id or part)
    if len(out) > MAX_EXCLUSIONS:
        raise KnownAppsError("too many known app exclusions")
    return frozenset(out)


@dataclass(frozen=True, slots=True)
class KnownAiApps:
    version: str
    apps: tuple[KnownAiApp, ...]

    @classmethod
    def from_yaml(cls, text: str) -> KnownAiApps:
        """Parse the shipped list; :class:`KnownAppsError` on any entry without source and date."""
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError:
            raise KnownAppsError("known app list is not valid YAML") from None
        if not isinstance(doc, Mapping):
            raise KnownAppsError("known app list must be a mapping")
        body: Mapping[str, Any] = doc  # pyright: ignore[reportUnknownVariableType]
        version = _date(body.get("version"))
        entries = body.get("apps")
        if version is None or not isinstance(entries, list):
            raise KnownAppsError("known app list needs a version date and an apps list")
        items: list[Any] = entries  # pyright: ignore[reportUnknownVariableType]
        if len(items) > _MAX_SHIPPED:
            raise KnownAppsError("known app list is too long")
        return cls(version.isoformat(), _unique(_entry(i) for i in items))

    def merged(self, additions: object = None, exclusions: object = None) -> KnownAiApps:
        """The list plus customer additions, minus exclusions (by key or application id)."""
        excluded = parse_exclusions(exclusions)
        added = parse_additions(additions)
        keep = [a for a in self.apps if a.key not in excluded and a.app_id not in excluded]
        taken = {a.app_id for a in keep} | {a.key for a in keep}
        for extra in added:
            if extra.key in excluded or extra.app_id in excluded:
                continue
            if extra.app_id in taken or extra.key in taken:
                continue  # a shipped entry already covers it
            keep.append(extra)
            taken |= {extra.app_id, extra.key}
        return replace(self, apps=tuple(keep))

    def by_app_id(self) -> dict[str, KnownAiApp]:
        return {a.app_id: a for a in self.apps}


def _unique(apps: Iterable[KnownAiApp]) -> tuple[KnownAiApp, ...]:
    out: list[KnownAiApp] = []
    keys: set[str] = set()
    ids: set[str] = set()
    for app in apps:
        if app.key in keys or app.app_id in ids:
            raise KnownAppsError("known app list repeats a key or an application id")
        keys.add(app.key)
        ids.add(app.app_id)
        out.append(app)
    return tuple(out)
