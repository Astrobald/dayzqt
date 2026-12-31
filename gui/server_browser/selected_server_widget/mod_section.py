"""Mod Section - Handle mod querying and display operations.

This module provides the functionality for querying server mods from various
sources (A2S, DZSA, Steam, BattleMetrics) and managing mod-related UI operations.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import Qt, QThreadPool
from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import QPushButton

from core.async_runtime import AsyncRuntime
from core.i18n import _
from gui.common.background_worker import Worker
from gui.server_browser.selected_server_components import (
    ServerModQueryService,
)

if TYPE_CHECKING:
    from core.interfaces.server_interfaces import (
        IA2SQueryLockManager,
        IModListApiService,
    )


class ModSection:
    """Mod section for handling mod queries and display."""

    def __init__(
        self,
        mod_query_service: ServerModQueryService,
        lock_manager: IA2SQueryLockManager,
        mod_list_api_service: IModListApiService | None = None,
    ) -> None:
        """Initialize the mod section.

        Args:
            mod_query_service: Service for querying server mods
            lock_manager: Manager for A2S query locks
            mod_list_api_service: Shared service for DZSA/Steam/BattleMetrics queries

        """
        self.mod_query_service = mod_query_service
        self._lock_manager = lock_manager
        self._mod_list_api_service: IModListApiService | None = mod_list_api_service

        # Button references (set by parent widget)
        self.find_mods_button: QPushButton | None = None
        self.refresh_infos_button: QPushButton | None = None

    def set_buttons(
        self, find_mods_button: QPushButton, refresh_infos_button: QPushButton
    ) -> None:
        """Set button references for UI state management.

        Args:
            find_mods_button: The "Find Mods" button
            refresh_infos_button: The "Refresh Infos" button

        """
        self.find_mods_button = find_mods_button
        self.refresh_infos_button = refresh_infos_button

    def start_mods_query_worker(
        self,
        server: dict[str, Any],
        on_finished: Callable[..., Any],
        on_error: Callable[..., Any],
    ) -> None:
        """Start background worker to query server mods.

        Args:
            server: Server data dictionary
            on_finished: Callback for successful completion
            on_error: Callback for error handling

        """
        worker = Worker(
            self._query_mods_worker, server=server, name="Query Server Mods"
        )
        worker.signals.result.connect(on_finished, Qt.ConnectionType.UniqueConnection)  # type: ignore[call-arg]
        worker.signals.error.connect(on_error, Qt.ConnectionType.UniqueConnection)  # type: ignore[call-arg]
        self._set_query_buttons_state(False)

        thread_pool: QThreadPool | None = QThreadPool.globalInstance()
        if thread_pool is not None:
            thread_pool.start(worker)

    def _query_mods_worker(
        self, server: dict[str, Any], **kwargs: Any
    ) -> dict[str, Any]:
        """Query server mods in background worker with centralized lock protection.

        Args:
            server: Server data dictionary
            **kwargs: Additional keyword arguments

        Returns:
            Updated server data with mod information

        """
        server_id = server.get("id")
        if not server_id:
            return dict(server, _query_skipped=True)

        # Try to acquire lock for this server
        if not self._lock_manager.try_acquire_server_lock(server_id):
            # Flag the skip so the finished handler does not treat the
            # unchanged dict as a successful query result.
            return dict(server, _query_skipped=True)

        try:
            return self.mod_query_service.query_and_store_server_mods(
                server, force_refresh=True
            )
        finally:
            # Always release lock
            self._lock_manager.release_server_lock(server_id)

    def query_mods_from_api_source(
        self,
        source: str,
        ip: str,
        port: int,
        server_name: str | None,
        battlemetrics_id: str | None,
        on_finished: Callable[..., Any],
        on_error: Callable[..., Any],
    ) -> None:
        """Query mods from the specified API source in a background worker.

        Args:
            source: API source name ("all", "dzsa", "steam", "battlemetrics")
            ip: Server IP address
            port: Server port
            server_name: Server name (optional)
            battlemetrics_id: BattleMetrics server ID (optional)
            on_finished: Callback for successful completion
            on_error: Callback for error handling

        """
        # Ensure AsyncRuntime is started before dispatching worker threads
        with contextlib.suppress(RuntimeError):
            AsyncRuntime().start()

        try:
            port = int(port)
        except (ValueError, TypeError):
            return

        self._set_query_buttons_state(False)
        if self.find_mods_button:
            self.find_mods_button.setText("\u23f3 " + _("Querying..."))

        worker = Worker(
            self._query_mods_api_worker,
            source=source,
            ip=ip,
            port=port,
            server_name=server_name,
            battlemetrics_id=battlemetrics_id,
            name=f"Query Mods ({source})",
        )
        worker.signals.result.connect(on_finished, Qt.ConnectionType.UniqueConnection)  # type: ignore[call-arg]
        worker.signals.error.connect(on_error, Qt.ConnectionType.UniqueConnection)  # type: ignore[call-arg]

        thread_pool: QThreadPool | None = QThreadPool.globalInstance()
        if thread_pool is not None:
            thread_pool.start(worker)
        else:
            self._set_query_buttons_state(True)
            if self.find_mods_button:
                self.find_mods_button.setText("\U0001f50d " + _("Find Mods"))

    def _query_mods_api_worker(
        self,
        source: str,
        ip: str,
        port: int,
        server_name: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Background worker: query mods from the specified API source.

        Args:
            source: API source name
            ip: Server IP address
            port: Server port
            server_name: Server name (optional)
            **kwargs: Additional keyword arguments including battlemetrics_id

        Returns:
            Dictionary with query results

        """
        service = self._get_mod_list_api_service()
        if service is None:
            return {
                "error": _("Mod list service not available"),
                "source": source,
            }

        if source == "all":
            # Query all sources and return best result
            all_result = service.query_all_sources(ip, port, server_name)
            all_result["ip"] = ip
            all_result["port"] = port
            return all_result

        out: dict[str, Any] = {"source": source, "ip": ip, "port": port}

        if source == "dzsa":
            mod_ids = service.query_dzsa(ip, port)
        elif source == "steam":
            mod_ids = service.query_steam(ip, port)
        elif source == "battlemetrics":
            battlemetrics_id = kwargs.get("battlemetrics_id")
            mod_ids = service.query_battlemetrics(
                ip, port, server_name, battlemetrics_id
            )
        else:
            mod_ids = None
            out["error"] = _("Unknown source: {}").format(source)

        out["mod_ids"] = mod_ids
        return out

    @Slot(str, str)
    def on_mod_query_progress(self, status: str, message: str) -> None:
        """Handle mod query progress updates from ServerModQueryService.

        Args:
            status: Progress status ("querying" or "fallback")
            message: Progress message to display

        """
        if self.find_mods_button is None:
            return

        if status == "querying":
            self.find_mods_button.setText("\u23f3 " + message)
            self.find_mods_button.setEnabled(False)
            self.find_mods_button.setToolTip(message)
        elif status == "fallback":
            self.find_mods_button.setText("\U0001f504 " + message)
            self.find_mods_button.setToolTip(message)

    @Slot(str)
    def show_offline_server_dialog(
        self,
        server_id: str,
        parent: Any,
        theme_manager: Any | None = None,
        preferences_controller: Any | None = None,
    ) -> None:
        """Show offline notification dialog with centralized lock.

        Args:
            server_id: Server identifier
            parent: Parent widget for the dialog
            theme_manager: Optional theme manager for custom dialogs
            preferences_controller: Optional preferences controller for custom dialogs

        """
        # Check if we can show dialog for this server
        if not self._lock_manager.can_show_dialog(server_id):
            return

        ServerModQueryService.show_offline_server_dialog(
            server_id,
            parent=parent,
            theme_manager=theme_manager,
            preferences_controller=preferences_controller,
        )

    def reset_find_mods_button(self) -> None:
        """Restore the default Find Mods label and tooltip after a query."""
        if self.find_mods_button is None:
            return
        self.find_mods_button.setText("\U0001f50d " + _("Find Mods"))
        self.find_mods_button.setEnabled(True)
        self.find_mods_button.setToolTip(_("Query mods"))

    def _set_query_buttons_state(self, enabled: bool) -> None:
        """Enable or disable query buttons based on A2S query state.

        Args:
            enabled: Whether buttons should be enabled

        """
        if self.refresh_infos_button:
            self._safe_set_enabled(self.refresh_infos_button, enabled)
        if self.find_mods_button:
            self._safe_set_enabled(self.find_mods_button, enabled)

        # Update button tooltips to reflect state
        if enabled:
            if self.refresh_infos_button:
                self._safe_set_tooltip(
                    self.refresh_infos_button,
                    _(
                        "<div><b>Refresh server infos</b><br>"
                        "Re-queries this server live, bypassing all caches: "
                        "ping, players, map, password status and mod list "
                        "(A2S + selected API source).</div>"
                    ),
                )
        else:
            if self.refresh_infos_button:
                self._safe_set_tooltip(
                    self.refresh_infos_button, "\u23f3 " + _("Query in progress...")
                )

    @staticmethod
    def _safe_set_enabled(widget: QPushButton, enabled: bool) -> None:
        """Safely set widget enabled state, handling RuntimeError.

        Args:
            widget: The button widget
            enabled: Whether the widget should be enabled

        """
        with contextlib.suppress(RuntimeError):
            widget.setEnabled(enabled)

    @staticmethod
    def _safe_set_tooltip(widget: QPushButton, tooltip: str) -> None:
        """Safely set widget tooltip, handling RuntimeError.

        Args:
            widget: The button widget
            tooltip: The tooltip text

        """
        with contextlib.suppress(RuntimeError):
            widget.setToolTip(tooltip)

    def _get_mod_list_api_service(self) -> IModListApiService | None:
        """Return the injected mod list API service, if available.

        Returns:
            IModListApiService instance or None if not available

        """
        return self._mod_list_api_service
