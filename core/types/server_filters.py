"""Typed representation of the server-browser filter criteria.

The filters widget produces a ``ServerFilters`` value; Qt signals and the
internal filter chain keep working on plain dicts, so the dataclass is
converted at the boundary via :meth:`to_dict` /
:meth:`ServerFilters.coerce`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ServerFilters:
    """Server-browser filter criteria as emitted by the filters widget.

    ``favorite_ids`` and ``recent_ids`` are injected internally by the
    filter applier and are not widget criteria.
    ``map_filter_service`` and
    ``mod_filter_service`` carry the live service objects used to rebuild
    the filter chain; they are stripped before filtering.
    """

    search_text: str = ""
    country: str = ""
    map: str = ""
    mod_filter: str = ""
    perspective: str = ""
    server_type: str = ""
    hide_modded: bool = False
    min_players: int = 0
    max_players: int = 0
    favorites_only: bool = False
    favorite_ids: list[str] | None = None
    recent_only: bool = False
    recent_ids: list[str] | None = None
    map_filter_service: Any | None = field(default=None, repr=False)
    mod_filter_service: Any | None = field(default=None, repr=False)

    def __getitem__(self, key: str) -> Any:
        """Dict-style read access for callers still treating filters as a dict."""
        return self.to_dict()[key]

    def __contains__(self, key: object) -> bool:
        """Dict-style membership test."""
        return key in self.to_dict()

    def get(self, key: str, default: Any = None) -> Any:
        """Dict-style ``get`` for callers treating filters as a dict."""
        return self.to_dict().get(key, default)

    def to_dict(self) -> dict[str, Any]:
        """Return the plain-dict form consumed by the filter chain.

        ``favorite_ids``/``recent_ids`` are emitted only when set: they are
        injected internally by the filter applier, never by the widget.
        """
        data: dict[str, Any] = {
            "search_text": self.search_text,
            "country": self.country,
            "map": self.map,
            "mod_filter": self.mod_filter,
            "perspective": self.perspective,
            "server_type": self.server_type,
            "hide_modded": self.hide_modded,
            "min_players": self.min_players,
            "max_players": self.max_players,
            "favorites_only": self.favorites_only,
            "recent_only": self.recent_only,
            "map_filter_service": self.map_filter_service,
            "mod_filter_service": self.mod_filter_service,
        }
        if self.favorite_ids is not None:
            data["favorite_ids"] = self.favorite_ids
        if self.recent_ids is not None:
            data["recent_ids"] = self.recent_ids
        return data

    @classmethod
    def coerce(cls, filters: dict[str, Any] | ServerFilters) -> dict[str, Any]:
        """Normalize a dict or ServerFilters into the plain-dict form."""
        if isinstance(filters, ServerFilters):
            return filters.to_dict()
        return dict(filters)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ServerFilters:
        """Build a ServerFilters from a plain filter dict."""
        return cls(
            search_text=str(data.get("search_text") or ""),
            country=str(data.get("country") or ""),
            map=str(data.get("map") or ""),
            mod_filter=str(data.get("mod_filter") or ""),
            perspective=str(data.get("perspective") or ""),
            server_type=str(data.get("server_type") or ""),
            hide_modded=bool(data.get("hide_modded", False)),
            min_players=int(data.get("min_players") or 0),
            max_players=int(data.get("max_players") or 0),
            favorites_only=bool(data.get("favorites_only", False)),
            favorite_ids=data.get("favorite_ids"),
            recent_only=bool(data.get("recent_only", False)),
            recent_ids=data.get("recent_ids"),
            map_filter_service=data.get("map_filter_service"),
            mod_filter_service=data.get("mod_filter_service"),
        )
