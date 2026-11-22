"""Tests for GeolocationManager."""

from unittest.mock import Mock

from gui.server_browser.components.geolocation_manager import GeolocationManager


class TestGeolocationManager:
    """Tests for GeolocationManager component."""

    def test_init_stores_controller(self) -> None:
        controller = Mock()
        manager = GeolocationManager(controller)
        assert manager._controller is controller

    def test_start_for_page_returns_when_geolocation_disabled(self) -> None:
        """Test that start_for_page exits early when geolocation is off."""
        controller = Mock()
        controller.preferences_controller.get.return_value = False
        manager = GeolocationManager(controller)
        manager.start_for_page()
        controller.geolocation_threadpool.start.assert_not_called()
