"""MainWindow operations handlers - extracted from MainWindow for better organization.

This module contains the handler classes that manage specific operations
in the main window, reducing its complexity and improving maintainability.

Classes:
    ModOperationsHandler: Handles mod-related menu actions (force update, clean unused)
    AcfManagementHandler: Handles ACF file management operations
    SettingsApplier: Applies settings changes in real-time
    ServerSourceHandler: Handles server source configuration changes
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import pyqtSlot as Slot

from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.main.settings_window import SettingsWindow
from gui.theme import theme_registry

from .server_source_handler import apply_server_source_change

logger = get_safe_logger(__name__)


class SettingsApplier:
    """Applies settings changes in real-time.

    Handles theme changes, server source updates, and other
    settings that need immediate application.

    Args:
        preferences_controller: Controller for application preferences.
        theme_manager: Manager for UI themes.
        menu_bar_manager: Manager for menu bar state.
        append_log: Callback to append log messages.
        server_source_factory: Factory used to create server sources.
        ctx: Application context forwarded to the settings window.

    """

    def __init__(
        self,
        preferences_controller: Any,
        theme_manager: Any,
        menu_bar_manager: Any,
        append_log: Callable[[str], None],
        server_source_factory: Any,
        ctx: Any = None,
    ) -> None:
        """Initialize the SettingsApplier."""
        self._preferences = preferences_controller
        self._theme_manager = theme_manager
        self._menu_bar_manager = menu_bar_manager
        self._append_log = append_log
        self._server_source_factory = server_source_factory
        self._ctx = ctx

    @Slot()
    def on_settings_clicked(self, parent: Any, tab_coordinator: Any) -> None:
        """Open settings window and handle configuration changes."""
        settings_window = SettingsWindow(self._preferences, self._ctx, parent=parent)

        # Connect to the settings_saved signal to apply changes in real-time
        settings_window.settings_saved.connect(
            lambda: self.on_settings_saved(tab_coordinator)
        )

        settings_window.exec()

    @Slot()
    def on_settings_saved(self, tab_coordinator: Any) -> None:
        """Handle real-time application of settings changes."""
        try:
            self._apply_server_source_settings(tab_coordinator)
            self._append_log(_("\u2699\ufe0f Settings saved and applied in real-time"))

        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.error("Error applying settings changes: %s", e)
            self._append_log(_("\u274c Error applying settings: {}").format(e))

    def _apply_server_source_settings(self, tab_coordinator: Any) -> None:
        """Apply server source settings in real-time without requiring restart."""
        if apply_server_source_change(
            self._preferences,
            self._server_source_factory,
            tab_coordinator,
            self._append_log,
        ):
            logger.info("Server source settings applied in real-time")

    @Slot(str)
    def on_theme_changed(self, theme_mode: str) -> None:
        """Handle theme change from menu bar."""
        self._preferences.set("theme_mode", theme_mode)
        definition = theme_registry.resolve_theme(theme_mode)
        self._preferences.set(
            "use_dark_theme",
            definition.is_dark if definition is not None else theme_mode == "Dark",
        )
        self._preferences.save_config()

        self._menu_bar_manager.update_theme_checkmarks(theme_mode)

        # Apply the theme to the UI immediately (persistence alone relies on
        # the config_saved signal, which may be deferred by the marshal).
        apply_theme = getattr(self._theme_manager, "apply_theme", None)
        if callable(apply_theme):
            apply_theme()

        logger.info("Theme changed to: %s", theme_mode)
