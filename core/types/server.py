"""Typed server record shared by the server browser layers.

``Server`` is a ``dict[str, Any]`` subclass: it stays fully compatible
with the plain dicts it replaces (JSON serializable, ``.get()``/``[]``
access, ``isinstance(..., dict)``) while exposing typed accessors for
the fields the application relies on — identity, API/house ranks,
country and favorite markers. Runtime enrichment fields are written
through the properties so their types stay checked.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

__all__ = ["Server"]


class Server(dict[str, Any]):
    """Server record combining source data with runtime enrichment."""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Server:
        """Return ``data`` as a Server.

        Server instances are returned as-is (identity preserved);
        plain dicts are copied into a new Server.
        """
        if isinstance(data, cls):
            return data
        return cls(data)

    def copy(self) -> Server:
        """Return a shallow Server copy for defensive-copy sites."""
        return Server(super().copy())

    # -- identity ------------------------------------------------------

    @staticmethod
    def key_of(data: Mapping[str, Any]) -> str | None:
        """Stable identity: ``ip:port``, falling back to ``id``."""
        ip = data.get("ip")
        port = data.get("port")
        if ip and port:
            return f"{ip}:{port}"
        server_id = data.get("id")
        return str(server_id) if server_id else None

    @property
    def key(self) -> str | None:
        """Stable identity of this server (see :meth:`key_of`)."""
        return Server.key_of(self)

    @property
    def server_id(self) -> str:
        """Server id as a string (empty when absent)."""
        return str(self.get("id") or "")

    @property
    def ip(self) -> str:
        """Server IP as a string (empty when absent)."""
        return str(self.get("ip") or "")

    @property
    def port(self) -> int | None:
        """Game port coerced to int when possible."""
        return _as_int(self.get("port"))

    @property
    def port_query(self) -> int | None:
        """Query port coerced to int when possible."""
        return _as_int(self.get("portQuery"))

    @property
    def name(self) -> str:
        """Server display name (empty when absent)."""
        return str(self.get("name") or "")

    @property
    def map_name(self) -> str:
        """Map identifier (empty when absent)."""
        return str(self.get("map") or "")

    @property
    def players(self) -> int:
        """Current player count (0 when absent)."""
        return _as_int(self.get("players")) or 0

    @property
    def max_players(self) -> int:
        """Player capacity (0 when absent)."""
        return _as_int(self.get("max_players")) or _as_int(self.get("maxPlayers")) or 0

    @property
    def ping(self) -> int | None:
        """Reported ping in ms when numeric."""
        return _as_int(self.get("ping"))

    @property
    def version(self) -> str:
        """Server version string (empty when absent)."""
        return str(self.get("version") or "")

    @property
    def mods(self) -> list[Any]:
        """Mod list as stored by the source."""
        return self.get("mods") or []

    @property
    def mod_ids(self) -> list[Any]:
        """Mod id list as stored by the source."""
        return self.get("modIds") or []

    @property
    def keywords(self) -> list[Any]:
        """Server keywords as stored by the source."""
        return self.get("keywords") or []

    @property
    def password(self) -> bool:
        """Whether the server requires a password."""
        return bool(self.get("password"))

    @property
    def official(self) -> bool:
        """Whether the server is flagged official."""
        return bool(self.get("official"))

    @property
    def battleye(self) -> bool:
        """Whether BattleEye is enabled."""
        return bool(self.get("battleye"))

    @property
    def vac(self) -> bool:
        """Whether VAC is enabled."""
        return bool(self.get("vac"))

    # -- runtime enrichment ----------------------------------------------

    @property
    def api_rank(self) -> int | None:
        """House/API rank assigned at runtime (``api_rank`` key)."""
        return _as_int(self.get("api_rank"))

    @api_rank.setter
    def api_rank(self, value: int | None) -> None:
        self["api_rank"] = value

    @property
    def rank(self) -> int | None:
        """Rank provided by the source API (``rank`` key)."""
        return _as_int(self.get("rank"))

    @rank.setter
    def rank(self, value: int | None) -> None:
        self["rank"] = value

    @property
    def display_rank(self) -> int | None:
        """Rank shown in the Rank column (``display_rank`` key)."""
        return _as_int(self.get("display_rank"))

    @display_rank.setter
    def display_rank(self, value: int | None) -> None:
        self["display_rank"] = value

    @property
    def country(self) -> str | None:
        """Resolved country code/name (``country`` key)."""
        value = self.get("country")
        return str(value) if value else None

    @country.setter
    def country(self, value: str | None) -> None:
        self["country"] = value

    @property
    def from_favorites(self) -> bool:
        """Whether the server was appended from the favorites list."""
        return bool(self.get("_from_favorites"))

    @from_favorites.setter
    def from_favorites(self, value: bool) -> None:
        self["_from_favorites"] = value

    @property
    def favorite_stale(self) -> bool:
        """Whether the favorite entry is stale (``_favorite_stale`` key)."""
        return bool(self.get("_favorite_stale"))

    @favorite_stale.setter
    def favorite_stale(self, value: bool) -> None:
        self["_favorite_stale"] = value


def _as_int(value: Any) -> int | None:
    """Best-effort int coercion for numeric server fields."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
