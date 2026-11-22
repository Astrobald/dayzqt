"""Tests for favorite staleness marking in ServerBrowserController."""

from typing import Any
from unittest.mock import MagicMock

from core.types.server import Server
from gui.server_browser.components.favorites_manager import FavoritesManager
from gui.server_browser.server_browser_controller import ServerBrowserController


def _server(ip: str, port: int, **extra: Any) -> Server:
    return Server({"id": f"{ip}:{port}", "ip": ip, "port": port, **extra})


class TestMarkStaleFavorites:
    """Tests for ServerBrowserController._mark_stale_favorites."""

    def _make_mixin(self, favorite_keys: set[str]) -> ServerBrowserController:
        mixin = ServerBrowserController.__new__(ServerBrowserController)
        service = MagicMock()
        service.is_favorite.side_effect = (
            lambda s: f"{s.get('ip')}:{s.get('port')}" in favorite_keys
        )
        mixin.server_manager_service = service
        mixin._favorites_manager = FavoritesManager(mixin)
        return mixin

    def test_marks_unresolved_favorite(self) -> None:
        """Favorites whose ip:port is unresolved get _favorite_stale."""
        fav = _server("1.1.1.1", 2302)
        other = _server("2.2.2.2", 2302)
        mixin = self._make_mixin({"1.1.1.1:2302", "2.2.2.2:2302"})
        mixin._all_servers = [fav, other]

        changed = mixin._mark_stale_favorites({"1.1.1.1:2302"})

        assert changed is True
        assert fav["_favorite_stale"] is True
        # Resolved favorites keep no stale flag (absent or False).
        assert not other.get("_favorite_stale")

    def test_clears_stale_flag_when_resolved(self) -> None:
        """A previously stale favorite is unflagged once resolved."""
        fav = _server("1.1.1.1", 2302, _favorite_stale=True)
        mixin = self._make_mixin({"1.1.1.1:2302"})
        mixin._all_servers = [fav]

        changed = mixin._mark_stale_favorites(set())

        assert changed is True
        assert fav["_favorite_stale"] is False

    def test_no_change_returns_false(self) -> None:
        """No flag change → returns False (no UI update needed)."""
        fav = _server("1.1.1.1", 2302, _favorite_stale=True)
        mixin = self._make_mixin({"1.1.1.1:2302"})
        mixin._all_servers = [fav]

        assert mixin._mark_stale_favorites({"1.1.1.1:2302"}) is False

    def test_non_favorites_untouched(self) -> None:
        """Non-favorite servers never receive the stale flag."""
        plain = _server("3.3.3.3", 2302)
        mixin = self._make_mixin(set())
        mixin._all_servers = [plain]

        mixin._mark_stale_favorites({"1.1.1.1:2302"})

        assert "_favorite_stale" not in plain


class TestOnFavoriteServersRefreshed:
    """Tests for _on_favorite_servers_refreshed unresolved propagation."""

    def _make_mixin(
        self,
    ) -> tuple[ServerBrowserController, MagicMock, MagicMock, MagicMock]:
        mixin = ServerBrowserController.__new__(ServerBrowserController)
        service = MagicMock()
        service.is_favorite.return_value = True
        service.add_favorite_server.return_value = False
        mixin.server_manager_service = service
        mixin._all_servers = []
        mixin._full_servers = []
        mixin._current_filters = {}
        mixin._mod_business_logic_service = None
        mixin.server_filter_service = MagicMock()
        apply_filters = MagicMock()
        update_ui = MagicMock()
        mixin.apply_filters = apply_filters  # type: ignore[method-assign]
        mixin._update_ui = update_ui  # type: ignore[method-assign]
        mixin._favorites_manager = FavoritesManager(mixin)
        return mixin, service, apply_filters, update_ui

    def test_unresolved_flag_stripped_before_persist(self) -> None:
        """_refresh_unresolved must not reach add_favorite_server."""
        mixin, service, _, _ = self._make_mixin()
        unresolved_fav = _server("1.1.1.1", 2302, _refresh_unresolved=True)

        mixin._on_favorite_servers_refreshed(([unresolved_fav], False))

        persisted = service.add_favorite_server.call_args[0][0]
        assert "_refresh_unresolved" not in persisted

    def test_stale_marked_and_ui_updated_without_data_change(self) -> None:
        """Stale marks trigger _update_ui even when needs_update is False."""
        mixin, _, apply_filters, update_ui = self._make_mixin()
        fav = _server("1.1.1.1", 2302)
        mixin._all_servers = [fav]
        unresolved_fav = _server("1.1.1.1", 2302, _refresh_unresolved=True)

        mixin._on_favorite_servers_refreshed(([unresolved_fav], False))

        assert fav["_favorite_stale"] is True
        update_ui.assert_called_once()
        apply_filters.assert_not_called()

    def test_empty_result_is_noop(self) -> None:
        """Empty refresh result does nothing."""
        mixin, service, _, update_ui = self._make_mixin()

        mixin._on_favorite_servers_refreshed(([], False))

        service.add_favorite_server.assert_not_called()
        update_ui.assert_not_called()
