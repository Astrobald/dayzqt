"""Menu bar management for the main window.

This module owns the menu bar manager, including File, Settings, Tools,
View, Theme, and Help menus with keyboard shortcuts and event handling.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtGui import QAction, QActionGroup
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QMenuBar,
    QMessageBox,
    QWidget,
)

from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory
from gui.common.menu_tooltip_position import install_menu_tooltip_position_filter
from gui.common.toast_notification import ToastLevel, show_toast
from gui.theming.theme_manager import get_available_themes

logger = get_safe_logger(__name__)

_MAX_RECENT_ENTRIES = 8


class IMenuBarManager:
    """Interface for managing the main window menu bar."""

    custom_menu_bar: QWidget | None

    def setup_menu_bar(
        self, main_window: QMainWindow, hide_native: bool = False
    ) -> None:
        """Set up the menu bar on the main window."""
        raise NotImplementedError

    def connect_settings_handler(self, handler: Callable[[], None]) -> None:
        """Connect the settings action handler."""
        raise NotImplementedError

    def connect_verify_files_handler(self, handler: Callable[[], None]) -> None:
        """Connect the verify files action handler."""
        raise NotImplementedError

    def connect_kill_dayz_handler(self, handler: Callable[[], None]) -> None:
        """Connect the kill dayz action handler."""
        raise NotImplementedError

    def connect_force_update_mods_handler(self, handler: Callable[[], None]) -> None:
        """Connect the force update mods action handler."""
        raise NotImplementedError

    def connect_clean_unused_mods_handler(self, handler: Callable[[], None]) -> None:
        """Connect the clean unused mods action handler."""
        raise NotImplementedError

    def connect_remove_acf_entry_handler(self, handler: Callable[[], None]) -> None:
        """Connect the remove acf entry action handler."""
        raise NotImplementedError

    def connect_repair_acf_handler(self, handler: Callable[[], None]) -> None:
        """Connect the repair acf file action handler."""
        raise NotImplementedError

    def connect_crash_diagnostic_handler(self, handler: Callable[[], None]) -> None:
        """Connect the crash diagnostic action handler."""
        raise NotImplementedError

    def connect_toggle_console_tab_handler(
        self, handler: Callable[[bool], None]
    ) -> None:
        """Connect the toggle console tab action handler."""
        raise NotImplementedError

    def connect_exit_handler(self, handler: Callable[[], None]) -> None:
        """Connect the exit action handler."""
        raise NotImplementedError

    def connect_recent_servers_provider(
        self, provider: Callable[[], list[tuple[str, str]]]
    ) -> None:
        """Connect the provider listing recent servers as (id, label)."""
        raise NotImplementedError

    def connect_recent_store_accessor(self, accessor: Callable[[], Any | None]) -> None:
        """Connect the accessor returning the recent visits store."""
        raise NotImplementedError

    def connect_recent_tab_accessors(
        self,
        tab_coordinator_accessor: Callable[[], Any | None],
        tabs_accessor: Callable[[], Any | None],
    ) -> None:
        """Connect the accessors resolving the server browser tab container."""
        raise NotImplementedError

    def get_recent_server_entries(self) -> list[tuple[str, str]]:
        """List recent servers as (identity, label) pairs for the Recent menu."""
        raise NotImplementedError

    def reconnect_to_recent_server(self, server_id: str) -> None:
        """Reconnect to a server picked from the Recent menu."""
        raise NotImplementedError

    def clear_recent_history(self) -> None:
        """Clear the recent servers history from the Recent menu."""
        raise NotImplementedError

    def connect_reconnect_handler(self, handler: Callable[[str], None]) -> None:
        """Connect the reconnect-to-server action handler."""
        raise NotImplementedError

    def connect_clear_recent_handler(self, handler: Callable[[], None]) -> None:
        """Connect the clear-recent-history action handler."""
        raise NotImplementedError

    def connect_theme_change_handler(self, handler: Callable[[str], None]) -> None:
        """Connect the theme change action handler."""
        raise NotImplementedError

    def update_theme_checkmarks(self, current_theme: str) -> None:
        """Update the theme menu checkmarks to reflect the current theme."""
        raise NotImplementedError

    def connect_about_handler(self, handler: Callable[[], None]) -> None:
        """Connect the about action handler."""
        raise NotImplementedError

    def connect_diagnostic_report_handler(self, handler: Callable[[], None]) -> None:
        """Connect the diagnostic report action handler."""
        raise NotImplementedError

    def set_console_tab_checked(self, checked: bool) -> None:
        """Set the checked state of the console tab menu action."""
        raise NotImplementedError


class MenuBarManager(IMenuBarManager):
    """Manages the main window menu bar with all application menus."""

    def __init__(self, preferences_controller: Any | None = None) -> None:
        """Initialize the menu bar manager."""
        self.settings_handler: Callable[[], None] | None = None
        self.verify_files_handler: Callable[[], None] | None = None
        self.kill_dayz_handler: Callable[[], None] | None = None
        self.force_update_mods_handler: Callable[[], None] | None = None
        self.clean_unused_mods_handler: Callable[[], None] | None = None
        self.remove_acf_entry_handler: Callable[[], None] | None = None
        self.repair_acf_handler: Callable[[], None] | None = None
        self.toggle_console_tab_handler: Callable[[bool], None] | None = None
        self.exit_handler: Callable[[], None] | None = None
        self.theme_change_handler: Callable[[str], None] | None = None
        self.about_handler: Callable[[], None] | None = None
        self.keyboard_shortcuts_handler: Callable[[], None] | None = None
        self.diagnostic_report_handler: Callable[[], None] | None = None
        self.crash_diagnostic_handler: Callable[[], None] | None = None
        self.recent_servers_provider: Callable[[], list[tuple[str, str]]] | None = None
        self.reconnect_handler: Callable[[str], None] | None = None
        self.clear_recent_handler: Callable[[], None] | None = None
        self._recent_store_accessor: Callable[[], Any | None] | None = None
        self._tab_coordinator_accessor: Callable[[], Any | None] | None = None
        self._tabs_accessor: Callable[[], Any | None] | None = None
        self._recent_menu: QMenu | None = None
        self._diagnostic_report_action: QAction | None = None
        self.theme_action_group: QActionGroup | None = None
        self.show_console_tab_action: QAction | None = None
        self.preferences_controller = preferences_controller
        self.custom_menu_bar: QWidget | None = None

    def setup_menu_bar(
        self, main_window: QMainWindow, hide_native: bool = False
    ) -> None:
        """Set up the menu bar with Settings, Tools, and Theme menus."""
        menubar = main_window.menuBar()
        if menubar is None:
            return
        if hide_native:
            menubar.hide()
            custom_menu_container = QWidget()
            custom_menu_layout = QHBoxLayout(custom_menu_container)
            custom_menu_layout.setContentsMargins(0, 0, 0, 0)
            custom_menu_layout.setSpacing(0)
            custom_menubar = QMenuBar()
            custom_menu_layout.addWidget(custom_menubar)
            self.custom_menu_bar = custom_menu_container
            self._setup_menus_on_bar(custom_menubar)
            return
        menubar.show()
        self._setup_menus_on_bar(menubar)

    def _setup_menus_on_bar(self, menubar: QMenuBar) -> None:
        """Set up menus on the given menu bar (native or custom)."""
        self._setup_file_menu(menubar)
        self._setup_settings_menu(menubar)
        self._setup_tools_menu(menubar)
        self._setup_view_menu(menubar)
        self._setup_theme_menu(menubar)
        self._setup_help_menu(menubar)
        for menu_action in menubar.actions():
            menu = menu_action.menu()
            if menu is not None:
                install_menu_tooltip_position_filter(menu)

    def _setup_file_menu(self, menubar: QMenuBar) -> None:
        """Set up the File menu with the Exit action and Recent submenu."""
        file_menu = menubar.addMenu(_("File"))
        if file_menu is not None:
            file_menu.setToolTipsVisible(True)
            exit_action = file_menu.addAction(_("Exit"))
            if exit_action is not None:
                exit_action.setShortcut("Ctrl+Q")
                exit_action.setStatusTip(_("Exit the application"))
                exit_action.setToolTip(
                    _(
                        "\U0001f6aa EXIT APPLICATION\n"
                        "• Closes DayZQt\n"
                        "• Saves current settings\n"
                        "• Shortcut: Ctrl+Q"
                    )
                )
                if self.exit_handler:
                    exit_action.triggered.connect(self.exit_handler)

            recent_menu = file_menu.addMenu(_("Recent"))
            if recent_menu is not None:
                recent_menu.setToolTipsVisible(True)
                install_menu_tooltip_position_filter(recent_menu)
                recent_menu.aboutToShow.connect(self._populate_recent_menu)
                self._recent_menu = recent_menu

    def _setup_settings_menu(self, menubar: QMenuBar) -> None:
        """Set up the Settings menu with preferences and mod options."""
        settings_menu = menubar.addMenu(_("Settings"))
        if settings_menu is not None:
            settings_menu.setToolTipsVisible(True)
            settings_action = settings_menu.addAction(_("Preferences..."))
            if settings_action is not None:
                settings_action.setStatusTip(_("Open the DayZQt preferences"))
                settings_action.setToolTip(
                    _(
                        "\u2699\ufe0f PREFERENCES\n"
                        "• Opens the settings window\n"
                        "• Configure launch, mods, interface and network options\n"
                        "• Changes are applied and saved automatically"
                    )
                )
                if self.settings_handler:
                    settings_action.triggered.connect(self.settings_handler)

            settings_menu.addSeparator()

            force_mod_verification_action = settings_menu.addAction(
                _("Force Mod Verification at Launch")
            )
            if force_mod_verification_action is not None:
                force_mod_verification_action.setCheckable(True)
                force_mod_verification_action.setStatusTip(
                    _("Force mod verification on launch, bypassing cache")
                )
                force_mod_verification_action.setToolTip(
                    _(
                        "\U0001f50d FORCE MOD VERIFICATION AT LAUNCH\n"
                        "• Bypasses local cache and fetches fresh data from Steam Workshop\n"
                        "• Ensures maximum accuracy but significantly increases launch time\n"
                        "• Requires stable internet connection\n"
                        "• Updates local cache with latest mod information\n\n"
                        "Use this when:\n"
                        "• Experiencing mod-related launch failures\n"
                        "• Suspecting cache corruption\n"
                        "• After known Steam Workshop updates\n"
                        "• First launch after system changes"
                    )
                )
                if self.preferences_controller:
                    force_mod_verification_action.setChecked(
                        self.preferences_controller.get("force_mod_verification", False)
                    )
                    force_mod_verification_action.toggled.connect(
                        self._on_force_mod_verification_toggled
                    )

            force_refresh_action = settings_menu.addAction(_("Force Startup Refresh"))
            if force_refresh_action is not None:
                force_refresh_action.setCheckable(True)
                force_refresh_action.setStatusTip(
                    _("Force refresh on startup, ignoring cache")
                )
                force_refresh_action.setToolTip(
                    _(
                        "\U0001f504 FORCE STARTUP REFRESH\n"
                        "• Forces a complete refresh of all data on startup\n"
                        "• Ignores cached server lists and mod information\n"
                        "• Useful if you suspect data is stale or corrupted\n"
                        "• May increase startup time temporarily"
                    )
                )
                if self.preferences_controller:
                    force_refresh_action.setChecked(
                        self.preferences_controller.get(
                            "force_refresh_on_startup", False
                        )
                    )
                    force_refresh_action.toggled.connect(
                        self._on_force_startup_refresh_toggled
                    )

    def _setup_tools_menu(self, menubar: QMenuBar) -> None:
        """Set up the Tools menu with verification, stop and mod actions."""
        tools_menu = menubar.addMenu(_("Tools"))
        if tools_menu is not None:
            tools_menu.setToolTipsVisible(True)
            verify_action = tools_menu.addAction(_("Verify Game Files..."))
            if verify_action is not None:
                verify_action.setStatusTip(
                    _("Verify DayZ game files integrity using Steam")
                )
                verify_action.setToolTip(
                    _(
                        "\U0001f50d VERIFY DAYZ GAME FILES INTEGRITY\n"
                        "• Opens Steam's file verification dialog for DayZ\n"
                        "• Compares all game files with Steam's database\n"
                        "• Downloads and repairs any corrupted or missing files\n"
                        "• Useful if you experience crashes or game errors\n"
                        "• Equivalent to: Steam → DayZ → Properties → Local Files → Verify integrity\n\n"
                        "Note: Steam client must be running and DayZ must be installed."
                    )
                )
                if self.verify_files_handler:
                    verify_action.triggered.connect(self.verify_files_handler)

            stop_action = tools_menu.addAction(_("Stop DayZ Process"))
            if stop_action is not None:
                stop_action.setStatusTip(_("Stop all running DayZ processes"))
                stop_action.setToolTip(
                    _(
                        "\U0001f6d1 STOP DAYZ PROCESS\n"
                        "• Stops all running DayZ processes (DayZ_x64.exe, DayZ_BE.exe)\n"
                        "• Uses Steam's clean stop method when possible\n"
                        "• Useful if the game is frozen or stuck in the background\n"
                        "• Use with caution: Unsaved progress in-game will be lost"
                    )
                )
                if self.kill_dayz_handler:
                    stop_action.triggered.connect(self.kill_dayz_handler)

            tools_menu.addSeparator()

            force_update_action = tools_menu.addAction(_("Force Update Local Mods"))
            if force_update_action is not None:
                force_update_action.setStatusTip(
                    _("Force an update check for all installed mods")
                )
                force_update_action.setToolTip(
                    _(
                        "\U0001f504 FORCE UPDATE LOCAL MODS\n"
                        "Forces all installed mods to check for updates from Steam Workshop.\n"
                        "This bypasses the normal timestamp caching."
                    )
                )
                if self.force_update_mods_handler:
                    force_update_action.triggered.connect(
                        self.force_update_mods_handler
                    )

            clean_unused_action = tools_menu.addAction(_("Clean Unused Mods"))
            if clean_unused_action is not None:
                clean_unused_action.setStatusTip(
                    _("Remove unused mods (not required by favorite servers)")
                )
                clean_unused_action.setToolTip(
                    _(
                        "\U0001f9f9 CLEAN UNUSED MODS\n"
                        "• Scans your installed mods\n"
                        "• Identifies mods not required by favorite servers\n"
                        "• Removes unused mods (preserves dependencies)\n"
                        "• Helps free up disk space"
                    )
                )
                if self.clean_unused_mods_handler:
                    clean_unused_action.triggered.connect(
                        self.clean_unused_mods_handler
                    )

            remove_acf_action = tools_menu.addAction(_("Remove ACF Entry"))
            if remove_acf_action is not None:
                remove_acf_action.setStatusTip(
                    _("Remove a specific mod entry from the ACF file")
                )
                remove_acf_action.setToolTip(
                    _(
                        "\U0001f5d1\ufe0f REMOVE ACF ENTRY\n"
                        "• Opens a dialog to enter a mod ID to remove from the ACF file\n"
                        "• Creates a backup of the ACF file before modification\n"
                        "• Useful for manually removing problematic mod entries\n"
                        "• Requires the mod ID (numeric string)"
                    )
                )
                if self.remove_acf_entry_handler:
                    remove_acf_action.triggered.connect(self.remove_acf_entry_handler)

            repair_acf_action = tools_menu.addAction(_("Repair ACF File..."))
            if repair_acf_action is not None:
                repair_acf_action.setStatusTip(
                    _("Remove ghost mod entries from the ACF file automatically")
                )
                repair_acf_action.setToolTip(
                    _(
                        "\U0001f527 REPAIR ACF FILE\n"
                        "• Removes ghost mods from the ACF file automatically\n"
                        "• A ghost mod is missing from disk and not required by your favorite servers\n"
                        "• Dependencies of required mods are always preserved\n"
                        "• Only the ACF file is edited; mod folders are left untouched\n"
                        "• A backup of the ACF file is created before modification"
                    )
                )
                if self.repair_acf_handler:
                    repair_acf_action.triggered.connect(self.repair_acf_handler)

    def _setup_view_menu(self, menubar: QMenuBar) -> None:
        """Set up the View menu with the Console tab toggle action."""
        view_menu = menubar.addMenu(_("View"))
        if view_menu is not None:
            view_menu.setToolTipsVisible(True)
            self.show_console_tab_action = view_menu.addAction(_("Show Console Tab"))
            if self.show_console_tab_action is not None:
                self.show_console_tab_action.setCheckable(True)
                if self.preferences_controller:
                    self.show_console_tab_action.setChecked(
                        bool(self.preferences_controller.get("show_console_tab", True))
                    )
                self.show_console_tab_action.setStatusTip(
                    _("Toggle visibility of the Console tab for application logs")
                )
                self.show_console_tab_action.setToolTip(
                    _(
                        "\U0001f5a5\ufe0f SHOW CONSOLE TAB\n"
                        "• Toggles the visibility of the Console tab.\n"
                        "• When enabled, a Console tab will display application logs.\n"
                        "• When disabled, logs are only visible in the terminal/command prompt."
                    )
                )
                if self.toggle_console_tab_handler:
                    toggle_handler = self.toggle_console_tab_handler
                    self.show_console_tab_action.triggered.connect(toggle_handler)

    def _setup_help_menu(self, menubar: QMenuBar) -> None:
        """Set up the Help menu with About and shortcut actions."""
        help_menu = menubar.addMenu(_("Help"))
        if help_menu is not None:
            help_menu.setToolTipsVisible(True)
            about_action = help_menu.addAction(_("About"))
            if about_action is not None:
                about_action.setStatusTip(_("Show information about DayZQt"))
                about_action.setToolTip(
                    _(
                        "\u2139\ufe0f ABOUT DAYZQT\n"
                        "• Shows the application name, version and license\n"
                        "• Displays the list of authors and contributors\n"
                        "• Provides links to the project and issue tracker"
                    )
                )
                if self.about_handler:
                    about_action.triggered.connect(self.about_handler)

            shortcuts_action = help_menu.addAction(_("Keyboard Shortcuts"))
            if shortcuts_action is not None:
                shortcuts_action.setStatusTip(_("Show keyboard shortcuts"))
                shortcuts_action.setToolTip(
                    _(
                        "\u2328\ufe0f KEYBOARD SHORTCUTS\n"
                        "• Lists every keyboard shortcut available in DayZQt\n"
                        "• Useful to navigate and trigger actions without the mouse"
                    )
                )
                if self.keyboard_shortcuts_handler:
                    shortcuts_action.triggered.connect(self.keyboard_shortcuts_handler)

            diagnostic_action = help_menu.addAction(_("Save Diagnostic Report"))
            if diagnostic_action is not None:
                self._diagnostic_report_action = diagnostic_action
                diagnostic_action.setStatusTip(_("Save a diagnostic report to a file"))
                diagnostic_action.setToolTip(
                    _(
                        "\U0001f4cb SAVE DIAGNOSTIC REPORT\n"
                        "• Collects environment, configuration and log information\n"
                        "• Saves everything to a text file you can share\n"
                        "• Useful when reporting a bug or investigating an issue"
                    )
                )
                if self.diagnostic_report_handler:
                    diagnostic_action.triggered.connect(self.diagnostic_report_handler)

            crash_diagnostic_action = help_menu.addAction(_("Crash diagnostic"))
            if crash_diagnostic_action is not None:
                crash_diagnostic_action.setStatusTip(
                    _("Show crash signatures detected after the last launch")
                )
                crash_diagnostic_action.setToolTip(
                    _(
                        "\U0001f4cb CRASH DIAGNOSTIC\n"
                        "• Lists crash signatures matched in the last DayZ log\n"
                        "• Shows plain-language explanations and remediation hints\n"
                        "• Available after a launch that ended prematurely"
                    )
                )
                if self.crash_diagnostic_handler:
                    crash_diagnostic_action.triggered.connect(
                        self.crash_diagnostic_handler
                    )

    def _populate_recent_menu(self) -> None:
        """Rebuild the Recent submenu entries each time it is opened."""
        menu = self._recent_menu
        if menu is None:
            return
        menu.clear()
        entries = self._resolve_recent_entries()
        if not entries:
            empty_action = menu.addAction(_("No recent servers"))
            if empty_action is not None:
                empty_action.setEnabled(False)
        else:
            for server_id, label in entries:
                action = menu.addAction(label)
                if action is None:
                    continue
                action.setToolTip(server_id)
                action.triggered.connect(
                    lambda _checked=False, sid=server_id: self._on_recent_pick(sid)
                )
            menu.addSeparator()
        clear_action = menu.addAction(_("Clear Recent History"))
        if clear_action is not None:
            clear_action.setToolTip(
                _("Remove all entries from the recent servers list")
            )
            if self.clear_recent_handler is not None and entries:
                clear_action.triggered.connect(self.clear_recent_handler)
            else:
                clear_action.setEnabled(False)

    def _on_recent_pick(self, server_id: str) -> None:
        """Forward a recent-server pick to the connected handler."""
        if self.reconnect_handler is not None:
            self.reconnect_handler(server_id)

    def _resolve_recent_entries(self) -> list[tuple[str, str]]:
        """Return recent entries from the connected provider or store."""
        if self.recent_servers_provider is not None:
            return self.recent_servers_provider()
        return self.get_recent_server_entries()

    def get_recent_server_entries(self) -> list[tuple[str, str]]:
        """List recent servers as (identity, label) pairs for the Recent menu."""
        if self._recent_store_accessor is None:
            return []
        store = self._recent_store_accessor()
        if store is None:
            return []
        try:
            ids = store.list_recent_ids()[:_MAX_RECENT_ENTRIES]
        except OSError:
            return []
        entries: list[tuple[str, str]] = []
        for server_id in ids:
            record = store.get_record(server_id)
            name = str((record or {}).get("name") or "").strip()
            entries.append((server_id, name or self.recent_fallback_label(server_id)))
        return entries

    @staticmethod
    def recent_fallback_label(server_id: str) -> str:
        """Return a readable ``ip:port`` label when no server name is stored."""
        candidate = server_id
        for prefix in ("steam_", "dzsa_"):
            if candidate.startswith(prefix):
                candidate = candidate[len(prefix) :]
                break
        if "_" in candidate:
            ip, _, port = candidate.rpartition("_")
            if "." in ip and port.isdigit():
                return f"{ip}:{port}"
        return server_id

    def reconnect_to_recent_server(self, server_id: str) -> None:
        """Reconnect to a server picked from the Recent menu."""
        coordinator = (
            self._tab_coordinator_accessor()
            if self._tab_coordinator_accessor is not None
            else None
        )
        if coordinator is None:
            return
        tab = coordinator.get_server_browser_tab()
        if tab is None:
            return
        # The Recent menu is global: bring the Server Browser tab forward
        # so the selection is actually visible to the user.
        tabs = self._tabs_accessor() if self._tabs_accessor is not None else None
        if tabs is not None:
            index = tabs.indexOf(tab)
            if index != -1:
                tabs.setCurrentIndex(index)
        tab.reconnect_to_server(server_id)

    def clear_recent_history(self) -> None:
        """Clear the recent servers history from the Recent menu."""
        coordinator = (
            self._tab_coordinator_accessor()
            if self._tab_coordinator_accessor is not None
            else None
        )
        if coordinator is None:
            return
        tab = coordinator.get_server_browser_tab()
        if tab is None:
            return
        reply = DialogFactory.question(
            QApplication.activeWindow(),
            None,
            self.preferences_controller,
            _("Clear Recent History"),
            _("Remove all servers from the recent history?\nThis cannot be undone."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        tab.clear_recent_history()
        show_toast(
            _("Recent history cleared"),
            ToastLevel.SUCCESS,
            parent=QApplication.activeWindow(),
        )

    def _setup_theme_menu(self, menubar: QMenuBar) -> None:
        """Set up the theme menu directly in the menu bar."""
        theme_menu = menubar.addMenu(_("Theme"))
        if theme_menu is not None:
            theme_menu.setToolTipsVisible(True)
            self.theme_action_group = QActionGroup(theme_menu)
            self.theme_action_group.setExclusive(True)
            available_themes = get_available_themes()
            for theme in available_themes:
                action = theme_menu.addAction(theme)
                if action is not None:
                    action.setCheckable(True)
                    self.theme_action_group.addAction(action)
                    if self.theme_change_handler is not None:
                        action.triggered.connect(
                            lambda checked, t=theme: (
                                self.theme_change_handler(t)
                                if self.theme_change_handler
                                else None
                            )
                        )
            theme_menu.setToolTip(_("Select application theme"))
            if self.preferences_controller is not None:
                current_theme = str(
                    self.preferences_controller.get("theme_mode", "Dark")
                )
                self.update_theme_checkmarks(current_theme)

    def update_theme_checkmarks(self, current_theme: str) -> None:
        """Update the checkmarks in the theme menu to reflect the current theme."""
        if self.theme_action_group is not None:
            for action in self.theme_action_group.actions():
                action.setChecked(action.text() == current_theme)

    def connect_settings_handler(self, handler: Callable[[], None]) -> None:
        """Connect the settings action handler."""
        self.settings_handler = handler

    def connect_verify_files_handler(self, handler: Callable[[], None]) -> None:
        """Connect the verify files action handler."""
        self.verify_files_handler = handler

    def connect_kill_dayz_handler(self, handler: Callable[[], None]) -> None:
        """Connect the kill dayz action handler."""
        self.kill_dayz_handler = handler

    def connect_force_update_mods_handler(self, handler: Callable[[], None]) -> None:
        """Connect the force update mods action handler."""
        self.force_update_mods_handler = handler

    def connect_clean_unused_mods_handler(self, handler: Callable[[], None]) -> None:
        """Connect the clean unused mods action handler."""
        self.clean_unused_mods_handler = handler

    def connect_remove_acf_entry_handler(self, handler: Callable[[], None]) -> None:
        """Connect the remove acf entry action handler."""
        self.remove_acf_entry_handler = handler

    def connect_repair_acf_handler(self, handler: Callable[[], None]) -> None:
        """Connect the repair acf file action handler."""
        self.repair_acf_handler = handler

    def connect_toggle_console_tab_handler(
        self, handler: Callable[[bool], None]
    ) -> None:
        """Connect the toggle console tab action handler."""
        self.toggle_console_tab_handler = handler

    def connect_exit_handler(self, handler: Callable[[], None]) -> None:
        """Connect the exit action handler."""
        self.exit_handler = handler

    def connect_recent_servers_provider(
        self, provider: Callable[[], list[tuple[str, str]]]
    ) -> None:
        """Connect the provider listing recent servers as (id, label)."""
        self.recent_servers_provider = provider

    def connect_recent_store_accessor(self, accessor: Callable[[], Any | None]) -> None:
        """Connect the accessor returning the recent visits store."""
        self._recent_store_accessor = accessor

    def connect_recent_tab_accessors(
        self,
        tab_coordinator_accessor: Callable[[], Any | None],
        tabs_accessor: Callable[[], Any | None],
    ) -> None:
        """Connect the accessors resolving the server browser tab container."""
        self._tab_coordinator_accessor = tab_coordinator_accessor
        self._tabs_accessor = tabs_accessor

    def connect_reconnect_handler(self, handler: Callable[[str], None]) -> None:
        """Connect the reconnect-to-server action handler."""
        self.reconnect_handler = handler

    def connect_clear_recent_handler(self, handler: Callable[[], None]) -> None:
        """Connect the clear-recent-history action handler."""
        self.clear_recent_handler = handler

    def connect_theme_change_handler(self, handler: Callable[[str], None]) -> None:
        """Connect the theme change action handler."""
        self.theme_change_handler = handler

    def connect_about_handler(self, handler: Callable[[], None]) -> None:
        """Connect the about action handler."""
        self.about_handler = handler

    def connect_keyboard_shortcuts_handler(self, handler: Callable[[], None]) -> None:
        """Connect the keyboard shortcuts action handler."""
        self.keyboard_shortcuts_handler = handler

    def set_diagnostic_report_action_enabled(self, enabled: bool) -> None:
        """Enable or disable the Save Diagnostic Report menu action."""
        if self._diagnostic_report_action is not None:
            self._diagnostic_report_action.setEnabled(enabled)

    def connect_diagnostic_report_handler(self, handler: Callable[[], None]) -> None:
        """Connect the diagnostic report action handler."""
        self.diagnostic_report_handler = handler

    def connect_crash_diagnostic_handler(self, handler: Callable[[], None]) -> None:
        """Connect the crash diagnostic action handler."""
        self.crash_diagnostic_handler = handler

    def set_console_tab_checked(self, checked: bool) -> None:
        """Set the checked state of the console tab menu action."""
        if self.show_console_tab_action:
            self.show_console_tab_action.setChecked(checked)

    def _on_force_startup_refresh_toggled(self, checked: bool) -> None:
        """Persist the force-refresh-on-startup preference."""
        if self.preferences_controller:
            self.preferences_controller.set("force_refresh_on_startup", checked)
            self.preferences_controller.save_config()

    def _on_force_mod_verification_toggled(self, checked: bool) -> None:
        """Persist the force-mod-verification preference."""
        if self.preferences_controller:
            self.preferences_controller.set("force_mod_verification", checked)
            self.preferences_controller.save_config()
