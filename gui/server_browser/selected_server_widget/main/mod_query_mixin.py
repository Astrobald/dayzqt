"""Mod query mixin for SelectedServerWidget."""

from __future__ import annotations

from typing import Any

from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import QMessageBox

from core.i18n import _, ngettext
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory

from .base_mixin import SelectedServerWidgetBase

logger = get_safe_logger(__name__)


__all__ = ["ModQueryMixin"]


class ModQueryMixin(SelectedServerWidgetBase):
    """Mod query handling methods extracted from SelectedServerWidget."""

    @Slot()
    def _on_refresh_infos_clicked(self) -> None:
        """Handle refresh button click by forcing an update, ignoring cache."""
        server = self._current_selected_server_full_data
        if not server:
            return

        server_id = server.get("id")
        if not server_id:
            return

        # Invalidate cache to force refresh
        self._cache.invalidate_server_cache(server_id)

        # Update display immediately to show "updating..." state
        self._disable_buttons_during_update()
        if self.refresh_infos_button:
            self.refresh_infos_button.setText("\u23f3 " + _("Refreshing..."))

        # Start update worker (bypass the A2S mods cache for a manual refresh)
        self._start_server_update_worker(
            dict(server, _force_refresh=True), self._last_display_rank
        )

    @Slot()
    def _on_find_mods_clicked(self) -> None:
        """Handle Find Mods button click."""
        server = self._current_selected_server_full_data
        if not server:
            return

        ip = server.get("ip")
        port = server.get("port")
        server_name = server.get("name")
        battlemetrics_id = server.get("id")

        if not ip or not port:
            logger.warning("Cannot query mods: server IP or port missing")
            return

        self._mod_section._set_query_buttons_state(False)
        if self.find_mods_button:
            self.find_mods_button.setText("\u23f3 " + _("Querying..."))

        seq = self._next_mod_query_seq()
        # Start the API query worker; stale results (selection changed
        # meanwhile) are dropped by the sequence guard.
        self._mod_section.query_mods_from_api_source(
            "all",
            ip,
            port,
            server_name,
            battlemetrics_id,
            self._make_stale_filtered_callback(self._on_mods_api_query_finished, seq),
            self._make_stale_filtered_callback(self._on_mods_api_query_error, seq),
        )

    @Slot(dict)
    def _on_mods_query_finished(self, server: dict[str, Any]) -> None:
        """Handle async mod query completion."""
        if server.pop("_query_skipped", False):
            # Lock was busy: the worker returned the input unchanged.
            # Restore the UI state without merging or prompting.
            if self.find_mods_button:
                self.find_mods_button.setText("\U0001f50d " + _("Find Mods"))
                self.find_mods_button.setEnabled(True)
                self.find_mods_button.setToolTip(_("Query mods"))
            self._mod_section._set_query_buttons_state(True)
            self.a2s_lock_state_changed.emit(False)
            return
        if not self._current_server_data.is_empty():
            # Update internal data with fresh info (Ping, Players, etc.)
            self._current_server_data.merge(server)

            # Clear dialog cache if server is now online
            server_id = server.get("id")
            server_status = server.get("status", "").lower()
            if server_id and server_status == "online":
                self._lock_manager.clear_dialog_cache(server_id)

            # Refresh the display with the new data
            current_server_data = self._current_server_data.get()
            if current_server_data is not None and self.display_manager:
                self.display_manager.update_server_display(current_server_data)

            # Update mod IDs in server data (atomic nested write)
            details = server.get("details", {})
            server_mod_ids = details.get("modIds", server.get("modIds", []))
            current_details = self._current_server_data.ensure_details()
            if current_details is not None:
                current_details["modIds"] = server_mod_ids

            self._final_mod_ids = server_mod_ids if server_mod_ids else None

            # Prompt for manual API fallback if mods are missing
            if not server_mod_ids and (
                DialogFactory.question(
                    self,
                    self.theme_manager,
                    self.preferences_controller,
                    _("A2S Mod Query Result"),
                    _("The server reported no mods or failed to respond.")
                    + "\n"
                    + _(
                        "Would you like to try querying an API source instead "
                        "to verify the mod list?"
                    ),
                    QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                )
                == QMessageBox.StandardButton.Ok
            ):
                self._on_find_mods_clicked()

            # Restore button state after query
            if self.find_mods_button:
                self.find_mods_button.setText("\U0001f50d " + _("Find Mods"))
                self.find_mods_button.setEnabled(True)
                self.find_mods_button.setToolTip(_("Query mods"))

            # Re-enable query buttons
            self._mod_section._set_query_buttons_state(True)
            self.a2s_lock_state_changed.emit(False)
            # Emit updated server data so the table refresh the Mods column
            self.server_data_updated.emit(current_server_data)

            # Update cache timestamp
            if server.get("id"):
                self._cache.set_server_info(str(server["id"]))

            if self._current_selected_server_full_data:
                self._apply_favorite_style(self._current_selected_server_full_data)

    @Slot(object)
    def _on_mods_query_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None:
        """Handle async mod query error."""
        _exc_type, value, _tb = error_tuple
        logger.warning(f"Failed to query mods asynchronously: {value}")

        # Restore button state after error
        if self.find_mods_button:
            self.find_mods_button.setText("\U0001f50d " + _("Find Mods"))
            self.find_mods_button.setEnabled(True)
            self.find_mods_button.setToolTip(_("Query mods"))

        self._enable_buttons_after_update()

        # Show user feedback with sanitized error message
        try:
            sanitized_error = self._validator.sanitize_error_message(value)
            DialogFactory.warning(
                self,
                self.theme_manager,
                self.preferences_controller,
                _("Mod Query Failed"),
                _("Failed to query server mods.")
                + " "
                + _("Please try again.")
                + "\n\n"
                + _("Error: {}").format(sanitized_error),
            )
        except RuntimeError:
            pass  # Widget already deleted

    @Slot(object)
    def _on_mods_api_query_finished(self, result: object) -> None:
        """Handle completion of API mod query."""
        if self.find_mods_button:
            self.find_mods_button.setText("\U0001f50d " + _("Find Mods"))
        self._mod_section._set_query_buttons_state(True)

        if not isinstance(result, dict):
            logger.error("Unexpected result type from mods API query")
            return

        source = result.get("source", "?")
        mod_ids = result.get("mod_ids")
        error = result.get("error")

        if error:
            DialogFactory.warning(
                self,
                self.theme_manager,
                self.preferences_controller,
                _("Mod Query Error"),
                _("Failed to query mods from {}:").format(source) + f"\n{error}",
            )
            return

        if mod_ids is None:
            DialogFactory.information(
                self,
                self.theme_manager,
                self.preferences_controller,
                _("Mods Not Found"),
                _("{} could not find this server.").format(source)
                + "\n\n"
                + _("The server may not be listed in this API source."),
            )
            return

        server = self._current_selected_server_full_data
        if server is None:
            return

        if mod_ids == ["modded"]:
            # Steam only flags the modded status without workshop IDs; fall
            # back to a direct A2S query to resolve the actual mod list
            # (mirrors the A2S -> API fallback in _on_mods_query_finished).
            logger.info(
                "%s reports server modded without workshop IDs, "
                "falling back to A2S query",
                source,
            )
            if self.find_mods_button:
                self.find_mods_button.setText("\u23f3 " + _("Querying..."))
            # Same query generation as the API call that led here: the
            # result must still belong to the current selection.
            seq = self._mod_query_sequence
            # The worker mutates its input on a background thread: hand it
            # a copy so the live selection is never touched concurrently.
            worker_server = dict(server)
            worker_details = server.get("details")
            if isinstance(worker_details, dict):
                worker_server["details"] = dict(worker_details)
            self.a2s_lock_state_changed.emit(True)
            self._mod_section.start_mods_query_worker(
                worker_server,
                self._make_stale_filtered_callback(self._on_mods_query_finished, seq),
                self._make_stale_filtered_callback(self._on_mods_query_error, seq),
            )
            return

        details = server.get("details")
        if not isinstance(details, dict):
            details = {}
            server["details"] = details
        details["modIds"] = mod_ids
        server["mod_source"] = source.upper() if source else "UNKNOWN"
        if mod_ids:
            server["mods"] = mod_ids
        elif "mods" in server:
            del server["mods"]

        self._final_mod_ids = mod_ids if mod_ids else None

        if self.display_manager:
            self.display_manager.update_server_display(server)

        self.server_data_updated.emit(server)

        if mod_ids:
            DialogFactory.information(
                self,
                self.theme_manager,
                self.preferences_controller,
                _("Mods Found"),
                ngettext(
                    "{} found {} mod for this server.",
                    "{} found {} mods for this server.",
                    len(mod_ids),
                ).format(source, len(mod_ids)),
            )
        else:
            DialogFactory.information(
                self,
                self.theme_manager,
                self.preferences_controller,
                _("Mods Found"),
                _("{} reports this server is vanilla (no mods).").format(source),
            )

    @Slot(object)
    def _on_mods_api_query_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None:
        """Handle error from API mod query worker."""
        _exc_type, value, _tb = error_tuple
        if self.find_mods_button:
            self.find_mods_button.setText("\U0001f50d " + _("Find Mods"))
        self._mod_section._set_query_buttons_state(True)
        logger.warning("Mods API query error: %s", value)
        DialogFactory.warning(
            self,
            self.theme_manager,
            self.preferences_controller,
            _("Mod Query Error"),
            f"{_('An error occurred while querying mods:')}\n{value}",
        )

    def on_favorites_changed(self) -> None:
        """Refresh the favorite button state when favorites change."""
        if self._current_selected_server_full_data and self.save_server_button:
            self.favorites_manager.update_favorite_button_state(
                self.save_server_button, self._current_selected_server_full_data
            )
            self._apply_favorite_style(self._current_selected_server_full_data)

    @Slot(str, str)
    def _on_mod_query_progress(self, status: str, message: str) -> None:
        """Handle mod query progress updates from ServerModQueryService."""
        self._mod_section.on_mod_query_progress(status, message)

    @Slot(str)
    def _show_offline_server_dialog(self, server_id: str) -> None:
        """Show offline notification dialog with centralized lock."""
        self._mod_section.show_offline_server_dialog(
            server_id,
            self,
            theme_manager=self.theme_manager,
            preferences_controller=self.preferences_controller,
        )
