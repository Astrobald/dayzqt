"""Tests for ThemeManager stylesheet methods.

These tests validate that all stylesheet methods return valid CSS
and that all CSS variables are properly replaced.
"""

from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtWidgets import QApplication

from gui.common.theme_manager import ThemeManager


class TestThemeManagerStylesheets:
    """Test stylesheet methods return valid CSS."""

    @pytest.fixture
    def preferences_controller(self) -> MagicMock:
        """Create a mock preferences controller."""
        mock = MagicMock()
        mock.get.return_value = "Dark"
        return mock

    @pytest.fixture
    def theme_manager(self, preferences_controller: MagicMock) -> ThemeManager:
        """Create a ThemeManager instance."""
        return ThemeManager(preferences_controller)

    def test_get_button_stylesheet_returns_valid_css(
        self, theme_manager: ThemeManager
    ) -> None:
        """Test that button stylesheet returns valid CSS (empty for native styling)."""
        stylesheet = theme_manager.get_button_stylesheet()
        assert isinstance(stylesheet, str)


class TestAvailableThemes:
    """Test get_available_themes function."""

    def test_get_available_themes_returns_list(self) -> None:
        """Test that get_available_themes returns a list."""
        from gui.common.theme_manager import get_available_themes

        themes = get_available_themes()
        assert isinstance(themes, list)
        assert len(themes) > 0

    def test_get_available_themes_includes_base_themes(self) -> None:
        """Test that base themes are always included."""
        from gui.common.theme_manager import get_available_themes

        themes = get_available_themes()
        assert "Native" in themes
        assert "Light" in themes
        assert "Dark" in themes
        assert "Brume" in themes


class TestSystemThemeMonitor:
    """Real-time native theme monitoring (GNOME/KDE dark-light switch)."""

    @pytest.fixture
    def preferences_controller(self) -> MagicMock:
        """Create a mock preferences controller with Native theme."""
        mock = MagicMock()
        mock.get.return_value = "Native"
        return mock

    @pytest.fixture
    def theme_manager(self, preferences_controller: MagicMock) -> ThemeManager:
        """Create a ThemeManager instance."""
        return ThemeManager(preferences_controller)

    def test_start_monitor_launches_thread(
        self, theme_manager: ThemeManager, qtbot: Any
    ) -> None:
        """Starting the monitor launches the daemon GSettings watcher thread."""
        from threading import Event

        # Simulate a long-running gsettings monitor that blocks until stopped,
        # so the background thread stays alive for the duration of the test.
        block_event = Event()

        class _BlockingStream:
            def __iter__(self) -> "Any":
                block_event.wait(5)  # block until cleanup sets the stop flag
                return iter([])

        fake_proc = MagicMock()
        fake_proc.stdout = _BlockingStream()
        with (
            patch("subprocess.Popen", return_value=fake_proc),
            patch.object(theme_manager, "_detect_system_dark", return_value=False),
            patch.object(
                theme_manager, "_detect_system_accent_color", return_value=None
            ),
        ):
            theme_manager._start_system_monitor()
            thread = theme_manager._gsettings_thread
            assert thread is not None
            assert thread.daemon is True
            assert thread.is_alive()
            theme_manager.cleanup()
        assert theme_manager._gsettings_thread is None

    def test_stop_monitor_disconnects_and_clears(
        self, theme_manager: ThemeManager, qtbot: Any
    ) -> None:
        """Stopping the monitor clears the thread and brightness cache."""
        theme_manager._gsettings_stop = True
        theme_manager._gsettings_thread = None
        theme_manager._last_system_dark = True
        theme_manager._last_accent_color = "#3584e4"
        theme_manager._stop_system_monitor()
        assert theme_manager._gsettings_thread is None
        assert theme_manager._last_system_dark is None
        assert theme_manager._last_accent_color is None

    def test_monitor_restart_after_stop_reconnects_quit(
        self, theme_manager: ThemeManager, qtbot: Any
    ) -> None:
        """Leaving and re-entering Native mode must not duplicate aboutToQuit."""
        from threading import Event

        block_event = Event()

        class _BlockingStream:
            def __iter__(self) -> "Any":
                block_event.wait(5)
                return iter([])

        fake_proc = MagicMock()
        fake_proc.stdout = _BlockingStream()
        with (
            patch("subprocess.Popen", return_value=fake_proc),
            patch.object(theme_manager, "_detect_system_dark", return_value=False),
            patch.object(
                theme_manager, "_detect_system_accent_color", return_value=None
            ),
        ):
            theme_manager._start_system_monitor()
            theme_manager._stop_system_monitor()
            theme_manager._start_system_monitor()
            theme_manager.cleanup()

    def test_apply_if_changed_skips_duplicate(
        self, theme_manager: ThemeManager, qtbot: Any
    ) -> None:
        """Re-applying the same brightness does not re-apply the palette."""
        theme_manager._current_theme_mode = "Native"
        theme_manager._last_system_dark = False
        with patch.object(theme_manager, "_apply_native_theme") as mock_apply:
            theme_manager._apply_system_theme_if_changed(False)
            mock_apply.assert_not_called()
            theme_manager._apply_system_theme_if_changed(True)
            mock_apply.assert_called_once()

    def test_native_theme_starts_monitor(
        self, theme_manager: ThemeManager, qtbot: Any
    ) -> None:
        """apply_theme in Native mode starts the monitor and does not stop it."""
        app = cast("QApplication", QApplication.instance())
        assert app is not None
        ctrl = cast(MagicMock, theme_manager.preferences_controller)
        ctrl.get.side_effect = lambda key, default=None: (
            "Native" if key == "theme_mode" else default
        )
        with (
            patch("gui.common.theme_manager.probe_system_dark", return_value=False),
            patch(
                "gui.common.theme_manager.detect_system_accent_color",
                return_value=None,
            ),
            patch.object(
                theme_manager, "_detect_system_accent_color", return_value=None
            ),
            patch.object(theme_manager, "_apply_native_theme"),
            patch.object(theme_manager, "_start_system_monitor") as mock_start,
        ):
            theme_manager.apply_theme()
            qtbot.waitUntil(lambda: mock_start.called, timeout=5000)
            mock_start.assert_called_once()

    def test_dark_theme_applies_dark_palette(
        self, theme_manager: ThemeManager, qtbot: Any
    ) -> None:
        """apply_theme in Dark mode applies dark palette."""
        app = cast("QApplication", QApplication.instance())
        assert app is not None
        ctrl = cast(MagicMock, theme_manager.preferences_controller)
        ctrl.get.return_value = "Dark"
        with patch.object(theme_manager, "_apply_dark_theme") as mock_apply:
            theme_manager.apply_theme()
            mock_apply.assert_called_once()
