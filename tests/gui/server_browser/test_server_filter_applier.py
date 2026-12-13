"""Tests for ServerFilterApplier."""

from typing import Any
from unittest.mock import MagicMock, Mock, patch

import pytest

from gui.server_browser.components.server_filter_applier import ServerFilterApplier


class TestServerFilterApplier:
    """Tests for ServerFilterApplier component."""

    def _make_controller(self) -> MagicMock:
        controller = MagicMock()
        controller.server_manager_service.get_favorite_server_ids.return_value = [
            "fav1",
            "fav2",
        ]
        controller._all_servers = []
        controller._filtered_servers = []
        controller._page_size = 20
        controller._current_page = 0
        controller._current_filters = {}
        controller._needs_sort = True
        controller.server_filter_service.last_filter_error = None
        controller.server_filter_service.filter_servers.return_value = []
        return controller

    def _make_applier(self) -> tuple[ServerFilterApplier, MagicMock]:
        controller = self._make_controller()
        applier = ServerFilterApplier(controller)
        return applier, controller

    def test_init(self) -> None:
        """Test initialization stores controller and None cache."""
        controller = self._make_controller()
        applier = ServerFilterApplier(controller)
        assert applier._controller is controller
        assert applier._favorite_ids_cache is None

    def test_invalidate_favorite_cache(self) -> None:
        """Test invalidate_favorite_cache sets cache to None (line 29)."""
        applier, _ = self._make_applier()
        applier._favorite_ids_cache = ["some_id"]
        applier.invalidate_favorite_cache()
        assert applier._favorite_ids_cache is None

    def test_apply_without_map_filter(self) -> None:
        """Test apply without map_filter_service in filters."""
        applier, controller = self._make_applier()
        filters: dict[str, Any] = {"favorites_only": True}
        applier.apply(filters)

        assert controller._current_filters is filters
        controller._ensure_favorites_are_included.assert_called_once()
        controller._sort_servers.assert_called_once()
        controller._update_ui.assert_called_once()
        controller._start_geolocation_for_page.assert_called_once()
        controller.server_filter_service.filter_servers.assert_called_once()

    def test_apply_sorts_when_list_dirty(self) -> None:
        """Filter change re-sorts only when _needs_sort is set."""
        applier, controller = self._make_applier()
        controller._needs_sort = True
        applier.apply({"favorites_only": True})
        controller._sort_servers.assert_called_once()

    def test_apply_skips_sort_when_list_clean(self) -> None:
        """Pure filter change must not re-sort an already sorted list."""
        applier, controller = self._make_applier()
        controller._needs_sort = False
        applier.apply({"favorites_only": True})
        controller._sort_servers.assert_not_called()
        controller.server_filter_service.filter_servers.assert_called_once()

    def test_prepare_skip_sort_never_sorts(self) -> None:
        """skip_sort=True bypasses sorting even when the list is dirty."""
        applier, controller = self._make_applier()
        controller._needs_sort = True
        applier._prepare({"favorites_only": True}, skip_sort=True)
        controller._sort_servers.assert_not_called()

    def test_apply_with_map_filter_service(self) -> None:
        """Test apply with map_filter_service triggers build_filter_chain (line 68)."""
        applier, controller = self._make_applier()
        controller.server_filter_service.build_filter_chain.return_value = MagicMock()
        filters: dict[str, Any] = {
            "map_filter_service": Mock(),
            "mod_filter_service": Mock(),
        }
        applier.apply(filters)

        controller.server_filter_service.build_filter_chain.assert_called_once()
        chain_mock = controller.server_filter_service.build_filter_chain.return_value
        assert controller.server_filter_service.filter_chain is chain_mock

    def test_log_info_favorites_only(self) -> None:
        """Test _log_info logs when favorites_only is set (line 114)."""
        applier, controller = self._make_applier()
        filters: dict[str, Any] = {"favorites_only": True}
        applier._log_info(filters)
        controller.server_filter_service.filter_servers.assert_not_called()

    def test_log_info_not_favorites_only(self) -> None:
        """Test _log_info does not log when favorites_only is not set."""
        applier, _controller = self._make_applier()
        filters: dict[str, Any] = {"some_other": True}
        applier._log_info(filters)


class TestFilterErrorAndRanking:
    """Coverage for filter-error toast and display rank assignment."""

    def test_apply_shows_toast_on_filter_error(self) -> None:
        """last_filter_error triggers a warning toast (lines 101-103)."""
        controller = MagicMock()
        controller.server_manager_service.get_favorite_server_ids.return_value = []
        controller._all_servers = []
        controller._filtered_servers = []
        controller._page_size = 20
        controller._current_page = 0
        controller._current_filters = {}
        controller._needs_sort = True
        controller.server_filter_service.last_filter_error = "boom"
        controller.server_filter_service.filter_servers.return_value = []
        applier = ServerFilterApplier(controller)
        with patch("gui.common.toast_notification.show_toast") as toast:
            applier.apply({"country": "FR"})
        toast.assert_called_once()

    def test_post_process_assigns_display_ranks(self) -> None:
        """Filtered servers get sequential display_rank values (line 112)."""
        controller = MagicMock()
        controller._filtered_servers = [{"id": "a"}, {"id": "b"}]
        controller._current_page = 0
        controller._page_size = 20
        controller.preferences_controller.get.return_value = 20
        controller.server_list_tab = MagicMock()
        applier = ServerFilterApplier(controller)
        applier._post_process()
        assert controller._filtered_servers[0]["display_rank"] == 1
        assert controller._filtered_servers[1]["display_rank"] == 2


class TestDeletedWidgetLogging:
    """Deleted-widget RuntimeErrors from deferred refreshes log at DEBUG."""

    def _controller_with_deleted_widget(self) -> MagicMock:
        controller = MagicMock()
        controller._all_servers = []
        controller.server_manager.update_country_list.return_value = ["France"]
        deleted = RuntimeError(
            "wrapped C/C++ object of type QComboBox has been deleted"
        )
        controller.server_manager.server_filters_widget.update_country_list.side_effect = (
            deleted
        )
        controller.server_manager.server_filters_widget.update_map_list.side_effect = (
            deleted
        )
        return controller

    def test_update_country_list_deleted_widget_logs_debug(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A deleted combo downgrades the country-list error to DEBUG."""
        import logging

        controller = self._controller_with_deleted_widget()
        applier = ServerFilterApplier(controller)
        with caplog.at_level(logging.DEBUG):
            applier.update_country_list()
        assert "widget deleted" in caplog.text
        assert "Error updating country list" not in caplog.text

    def test_update_map_list_deleted_widget_logs_debug(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A deleted combo downgrades the map-list error to DEBUG."""
        import logging

        controller = self._controller_with_deleted_widget()
        applier = ServerFilterApplier(controller)
        with caplog.at_level(logging.DEBUG):
            applier.update_map_list()
        assert "widget deleted" in caplog.text
        assert "Error updating map list" not in caplog.text
