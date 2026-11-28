"""Regression tests for favorite pinning in the background sort/filter path.

The SQLite-backed filter path replaces the sorted input with the full
server cache, bypassing the favorite-aware two-pass sort. Favorites must
be merged back at the top of the result so they are visible on the first
page immediately.
"""

from typing import Any
from unittest.mock import MagicMock

from gui.server_browser.components.server_filter_applier import ServerFilterApplier


def _server(ip: str, port: int, name: str = "srv") -> dict[str, Any]:
    return {"id": f"{ip}:{port}", "ip": ip, "port": port, "name": name}


class TestMergePinnedFavorites:
    """Tests for ServerFilterApplier.merge_pinned_favorites."""

    def _make_applier(
        self, favorite_keys: set[str]
    ) -> tuple[ServerFilterApplier, MagicMock]:
        controller = MagicMock()
        service = MagicMock()
        service.is_favorite.side_effect = (
            lambda s: f"{s.get('ip')}:{s.get('port')}" in favorite_keys
        )
        controller.server_manager_service = service
        filter_service = MagicMock()
        # Default: filters pass everything through unchanged.
        filter_service.filter_servers.side_effect = lambda servers, _filters: list(
            servers
        )
        controller.server_filter_service = filter_service
        return ServerFilterApplier(controller), filter_service

    def test_favorites_pinned_on_top_of_sql_filtered_result(self) -> None:
        """Favorites scattered in the cache result are moved to the top."""
        fav = _server("1.1.1.1", 2302, "fav")
        others = [
            _server("2.2.2.2", 2302, "a"),
            fav | {"id": "cache-copy"},  # same ip:port, different object
            _server("3.3.3.3", 2302, "b"),
        ]
        applier, _ = self._make_applier({"1.1.1.1:2302"})
        sorted_servers = [fav, *others[:1], *others[2:]]

        result = applier.merge_pinned_favorites(sorted_servers, list(others), {})

        assert result[0]["name"] == "fav"
        # The cache copy of the favorite is deduplicated, not duplicated.
        assert sum(1 for s in result if s["ip"] == "1.1.1.1") == 1
        assert [s["name"] for s in result[1:]] == ["a", "b"]

    def test_favorite_missing_from_cache_is_added(self) -> None:
        """A favorite appended by ensure_included (absent from cache) is added."""
        fav = _server("9.9.9.9", 2302, "offline-fav")
        others = [_server("2.2.2.2", 2302, "a")]
        applier, _ = self._make_applier({"9.9.9.9:2302"})

        result = applier.merge_pinned_favorites([fav, *others], others, {})

        assert result[0] is fav
        assert result[1]["name"] == "a"

    def test_no_favorites_returns_filtered_unchanged(self) -> None:
        """Without favorites the filtered result is returned as-is."""
        servers = [_server("2.2.2.2", 2302), _server("3.3.3.3", 2302)]
        applier, _ = self._make_applier(set())

        result = applier.merge_pinned_favorites(servers, list(servers), {})

        assert result == servers

    def test_favorites_respect_active_filters(self) -> None:
        """Favorites that do not match the filters are not force-added."""
        fav_kept = _server("1.1.1.1", 2302, "kept")
        fav_dropped = _server("4.4.4.4", 2302, "dropped")
        others = [_server("2.2.2.2", 2302, "a")]
        applier, filter_service = self._make_applier({"1.1.1.1:2302", "4.4.4.4:2302"})
        filter_service.filter_servers.side_effect = lambda servers, _filters: [
            s for s in servers if s["name"] != "dropped"
        ]

        result = applier.merge_pinned_favorites(
            [fav_kept, fav_dropped, *others], list(others), {}
        )

        assert [s["name"] for s in result] == ["kept", "a"]

    def test_non_favorite_order_preserved(self) -> None:
        """Non-favorite servers keep their filtered order after favorites."""
        fav = _server("1.1.1.1", 2302, "fav")
        others = [
            _server("5.5.5.5", 2302, "e"),
            _server("6.6.6.6", 2302, "f"),
            _server("7.7.7.7", 2302, "g"),
        ]
        applier, _ = self._make_applier({"1.1.1.1:2302"})

        result = applier.merge_pinned_favorites([fav, *others], others, {})

        assert [s["name"] for s in result] == ["fav", "e", "f", "g"]
