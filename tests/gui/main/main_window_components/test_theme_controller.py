"""Tests for ThemeController."""

from unittest.mock import MagicMock, Mock

import pytest

from gui.main.main_window_components.theme_controller import (
    IThemeController,
    ThemeController,
)


class TestIThemeController:
    """Tests for the IThemeController interface."""

    def test_apply_initial_theme_raises_not_implemented(self) -> None:
        """The interface base raises NotImplementedError (line 22)."""
        controller = IThemeController()
        try:
            controller.apply_initial_theme()
            pytest.fail("Should have raised NotImplementedError")
        except NotImplementedError:
            pass


class TestThemeController:
    """Tests for ThemeController."""

    def _make_controller(self) -> tuple[ThemeController, Mock, Mock]:
        theme_manager = Mock()
        preferences_controller = Mock()
        preferences_controller.config_saved = MagicMock()
        controller = ThemeController(theme_manager, preferences_controller)
        return controller, theme_manager, preferences_controller

    def test_init_connects_config_saved(self) -> None:
        """Constructor connects config_saved signal to _on_config_saved."""
        theme_manager = Mock()
        preferences_controller = Mock()
        preferences_controller.config_saved = MagicMock()

        ThemeController(theme_manager, preferences_controller)

        preferences_controller.config_saved.connect.assert_called_once()

    def test_apply_initial_theme(self) -> None:
        """apply_initial_theme calls apply_theme and update_button_style."""
        controller, theme_manager, _ = self._make_controller()
        controller.apply_initial_theme()
        theme_manager.apply_theme.assert_called_once()
        theme_manager.update_button_style.assert_called_once()

    def test_on_config_saved_applies_theme(self) -> None:
        """_on_config_saved (lines 51-52) applies theme on config save."""
        _controller, theme_manager, prefs = self._make_controller()

        # Get the callback that was connected
        connect_call = prefs.config_saved.connect.call_args
        callback = connect_call[0][0]
        callback()

        theme_manager.apply_theme.assert_called_once()
        theme_manager.update_button_style.assert_called_once()
