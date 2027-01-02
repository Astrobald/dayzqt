"""Status bar controller for the main window.

This module keeps the status bar synchronized with the server browser tab:
refresh busy indicator, server address and counts, mod counters, cache
freshness, and the pre-launch mods summary pinned to the tab bar.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel

from core.i18n import _
from core.utils.safe_logging import get_safe_logger

logger = get_safe_logger(__name__)


class StatusBarController:
    """Connect the status bar manager to the server browser tab signals.

    Args:
        status_bar_manager: Status bar manager receiving the live indicators.
        get_server_browser_tab: Accessor returning the server browser tab.
        get_tabs: Accessor returning the main tab widget.
        get_services_available: Accessor returning the last known Steam
            services reachability.
        update_cache_freshness: Callback refreshing the cache freshness
            indicator at call time.
        refresh_mod_update_count: Callback refreshing the mod update count for
            a server browser tab at call time.
        on_summary_message_changed: Callback receiving pre-launch mods summary
            updates.
        on_tab_changed_summary_visibility: Callback receiving tab index
            changes for the summary corner widget.

    """

    def __init__(
        self,
        status_bar_manager: Any,
        *,
        get_server_browser_tab: Callable[[], Any],
        get_tabs: Callable[[], Any],
        get_services_available: Callable[[], bool | None],
        update_cache_freshness: Callable[[], None],
        refresh_mod_update_count: Callable[[Any], None],
        on_summary_message_changed: Callable[[str], None],
        on_tab_changed_summary_visibility: Callable[[int], None],
    ) -> None:
        """Initialize the status bar controller."""
        self._status_bar_manager = status_bar_manager
        self._get_server_browser_tab = get_server_browser_tab
        self._get_tabs = get_tabs
        self._get_services_available = get_services_available
        self._update_cache_freshness_cb = update_cache_freshness
        self._refresh_mod_update_count_cb = refresh_mod_update_count
        self._summary_message_cb = on_summary_message_changed
        self._tab_changed_cb = on_tab_changed_summary_visibility
        self._summary_corner_label: QLabel | None = None
        self._summary_message = ""

    @property
    def summary_corner_label(self) -> QLabel | None:
        """Corner label showing the pre-launch mods summary."""
        return self._summary_corner_label

    @summary_corner_label.setter
    def summary_corner_label(self, label: QLabel | None) -> None:
        """Set the pre-launch mods summary corner label."""
        self._summary_corner_label = label

    @property
    def summary_message(self) -> str:
        """Current pre-launch mods summary text."""
        return self._summary_message

    @summary_message.setter
    def summary_message(self, message: str) -> None:
        """Set the current pre-launch mods summary text."""
        self._summary_message = message

    def _wire_status_bar_to_server_browser(self) -> None:
        """Connect the status bar manager to the server browser tab signals.

        Wires server-address, mod-count, and refresh-busy indicators so the
        status bar reflects live state from the server browser.
        """
        server_browser_tab = self._get_server_browser_tab()
        if server_browser_tab is None:
            return
        # Replay the last known availability so late-created widgets match
        # the current degraded state.
        services_available = self._get_services_available()
        if services_available is not None:
            server_browser_tab.set_services_available(services_available)
        controller = server_browser_tab.controller
        controller.signals.refresh_started.connect(
            lambda: self._status_bar_manager.begin_busy(_("Refreshing servers..."))
        )
        controller.signals.refresh_finished.connect(self._status_bar_manager.end_busy)
        controller.signals.refresh_finished.connect(
            lambda: self._update_cache_freshness_cb()
        )

        mods_widget = getattr(
            getattr(server_browser_tab, "mods_panel", None), "widget", None
        )
        if mods_widget is not None and hasattr(mods_widget, "mod_count_updated"):
            mods_widget.mod_count_updated.connect(
                self._status_bar_manager.update_mod_count
            )
        if mods_widget is not None and hasattr(mods_widget, "mods_status_changed"):
            mods_widget.mods_status_changed.connect(
                lambda: self._refresh_mod_update_count_cb(server_browser_tab)
            )

        # Pre-launch mods summary pinned to the right end of the tab bar.
        label = QLabel()
        label.setContentsMargins(0, 0, 6, 6)
        label.setVisible(False)
        self._summary_corner_label = label
        self._summary_message = ""
        tabs = self._get_tabs()
        tabs.setCornerWidget(label, Qt.Corner.TopRightCorner)
        tabs.currentChanged.connect(self._tab_changed_cb)
        if mods_widget is not None and hasattr(mods_widget, "summary_message_changed"):
            mods_widget.summary_message_changed.connect(self._summary_message_cb)

        # Server address indicator: update when a server is selected,
        # clear when the mods list is hidden (right panel collapsed).
        def _on_server_selected(server: dict[str, Any]) -> None:
            self._status_bar_manager.update_server_address(
                str(server.get("ip", "")),
                server.get("port", ""),
            )
            # Update server count
            current_controller = server_browser_tab.controller
            total_count = current_controller.get_total_servers_count()
            filtered_count = current_controller.get_filtered_servers_count()
            self._status_bar_manager.update_server_count(filtered_count, total_count)
            self._update_cache_freshness_cb()
            # Mod statuses are still loading at selection time; the real
            # count is refreshed when mods_status_changed fires.
            self._refresh_mod_update_count_cb(server_browser_tab)

        server_browser_tab.server_selected.connect(_on_server_selected)
        server_browser_tab.table_panel.hide_mods_requested.connect(
            self._status_bar_manager.clear_server_address
        )
        server_browser_tab.table_panel.hide_mods_requested.connect(
            self._status_bar_manager.clear_mod_count
        )
        server_browser_tab.table_panel.hide_mods_requested.connect(
            self._status_bar_manager.clear_mod_update_count
        )
        server_browser_tab.server_count_changed.connect(
            self._status_bar_manager.update_server_count
        )

    def _on_mods_summary_message(self, msg: str) -> None:
        """Display the mods pre-launch summary in the tab-bar corner."""
        self._summary_message = msg
        label = self._summary_corner_label
        assert label is not None
        label.setText(msg)
        label.setToolTip(msg)
        label.setVisible(bool(msg) and not self._get_tabs().currentIndex())

    def _on_tab_changed_summary_visibility(self, index: int) -> None:
        """Keep the summary corner visible only on the Server Browser tab."""
        label = self._summary_corner_label
        assert label is not None
        label.setVisible(bool(self._summary_message) and not index)

    def _refresh_mod_update_count(self, server_browser_tab: Any) -> None:
        """Refresh the status-bar mod update count for the current server."""
        mods_panel = getattr(server_browser_tab, "mods_panel", None)
        widget = getattr(mods_panel, "widget", None) if mods_panel else None
        if widget is None or not widget.has_current_mods:
            self._status_bar_manager.clear_mod_update_count()
            return
        try:
            count = len(widget.get_mods_needing_update())
        except (AttributeError, TypeError):
            self._status_bar_manager.clear_mod_update_count()
            return
        self._status_bar_manager.update_mod_update_count(count)

    def _update_status_bar_cache_freshness(self) -> None:
        """Refresh the cache freshness indicator from the active server source."""
        try:
            controller = None
            server_browser_tab = self._get_server_browser_tab()
            if server_browser_tab is not None:
                controller = server_browser_tab.controller
            cache_service = getattr(
                self._status_bar_manager, "servers_cache_service", None
            )
            cache_key = None
            if controller is not None:
                source = getattr(controller, "server_source", None)
                cache_key = getattr(source, "cache_key", None)
            if cache_key is not None:
                self._status_bar_manager.set_cache_key(str(cache_key))
            if cache_service is not None and cache_key is not None:
                age = cache_service.get_cache_age(str(cache_key))
                self._status_bar_manager.update_cache_freshness(age)
            else:
                self._status_bar_manager.refresh_cache_freshness()
        except Exception as e:
            logger.debug("Cache freshness update failed: %s", e)
            self._status_bar_manager.clear_cache_freshness()
