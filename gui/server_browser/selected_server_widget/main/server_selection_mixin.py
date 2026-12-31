"""Server selection mixin for SelectedServerWidget."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import Qt, QThreadPool
from PyQt6.QtCore import pyqtSlot as Slot

from core.i18n import _
from core.utils.preference_values import pref_int
from core.utils.safe_logging import get_safe_logger
from core.utils.server_details import details_of
from gui.common.background_worker import Worker
from gui.common.dialog_factory import DialogFactory
from gui.server_browser.selected_server_components import ServerUpdateError

from .base_mixin import SelectedServerWidgetBase

logger = get_safe_logger(__name__)


__all__ = ["ServerSelectionMixin"]


class ServerSelectionMixin(SelectedServerWidgetBase):
    """Server selection and update methods extracted from SelectedServerWidget."""

    @property
    def _final_mod_ids(self) -> list[str] | None:
        """Get the final mod IDs (single source: the controller)."""
        return self._controller._final_mod_ids

    @_final_mod_ids.setter
    def _final_mod_ids(self, mod_ids: list[str] | None) -> None:
        """Set the final mod IDs on the controller."""
        self._controller._final_mod_ids = mod_ids

    def _next_mod_query_seq(self) -> int:
        """Allocate a new monotonically-increasing sequence number."""
        self._mod_query_sequence += 1
        return self._mod_query_sequence

    def _is_mod_query_seq_current(self, seq: int) -> bool:
        """Return True if ``seq`` is the most recently issued sequence."""
        return seq == self._mod_query_sequence

    def _make_stale_filtered_callback(
        self,
        callback: Callable[[Any], None],
        seq: int,
    ) -> Callable[[Any], None]:
        """Wrap a callback so stale results (older ``seq``) are dropped."""

        def filtered(result: Any) -> None:
            if not self._is_mod_query_seq_current(seq):
                logger.debug(
                    "Discarding stale mod-query result (seq=%d, current=%d)",
                    seq,
                    self._mod_query_sequence,
                )
                return
            callback(result)

        return filtered

    def update_selected_server(
        self, server: dict[str, Any], display_rank: int | None = None
    ) -> bool:
        """Public entry point used by table click, IP search, direct connect.

        Returns:
            True when the server was accepted, False when rejected as
            invalid (previous selection retained).

        """
        if not self._validator.validate_server_data(server):
            logger.warning(
                f"Invalid server data, skipping update for server: "
                f"{server.get('name', 'Unknown')}"
            )
            return False

        server_name = server.get("name", "Unknown")
        server_id = server.get("id", "Unknown")
        logger.info(
            f"Server '{server_name}' (ID: {server_id}) selected, refreshing data"
        )
        self._current_selected_server_full_data = server
        # The mod list is unknown until the update worker repopulates it;
        # never carry another server's IDs into the launch fallback.
        self._final_mod_ids = None
        # Invalidate any in-flight mod/API query: its result belongs to the
        # previously selected server and must not merge into this one.
        self._next_mod_query_seq()
        self._reset_mod_query_buttons()
        self._controller.select_server(server)
        self._display_initial_server_data(server, display_rank)
        self._update_favorite_button(server)
        # Validator guarantees ip/port are present: always refresh via A2S
        self._start_server_update_worker(server, display_rank)
        return True

    def update_selected_server_cached_only(
        self, server: dict[str, Any], display_rank: int | None = None
    ) -> bool:
        """Public entry point used for cached updates (row focus during scroll).

        Returns:
            True when the server was accepted, False when rejected as
            invalid (previous selection retained).

        """
        # Validate server data before processing
        if not self._validator.validate_server_data(server):
            logger.warning(
                "Invalid server data, skipping cached update for server: %s",
                server.get("name", "Unknown"),
            )
            return False

        server_name = server.get("name", "Unknown")
        server_id = server.get("id", "Unknown")
        logger.info(
            f"Server '{server_name}' (ID: {server_id}) selected using cached data"
        )
        self._current_selected_server_full_data = server
        # Same reset as update_selected_server(): cached data may not carry
        # the mod list, and another server's IDs must not leak into launch.
        self._final_mod_ids = None
        # Same invalidation as update_selected_server(): in-flight mod/API
        # query results belong to the previously selected server.
        self._next_mod_query_seq()
        # Invalidate any in-flight update worker too: when the TTL skips
        # starting a new worker, its sequence must not pass the finished
        # handler's check and overwrite this selection with stale data.
        self._update_sequence += 1
        self._reset_mod_query_buttons()
        # Keep the controller's selected-server state in sync so that actions
        # relying on it (e.g. the favorite toggle via request_save) work even
        # on the cached-only selection path. Mirrors update_selected_server().
        self._controller.select_server(server)
        self._display_cached_server_data(server, display_rank)
        if self.save_server_button:
            self._update_favorite_button(server)

        should_refresh = self._should_refresh_server_cache(server_id)

        # Vanilla guard for cache-only path (TTL still valid):
        # always explicitly set button states from available data
        self._enable_buttons_after_update()

        # If cache is expired, start background worker to refresh server data
        if should_refresh and server.get("ip") and server.get("port"):
            self._start_server_update_worker(server, display_rank)
        return True

    def _display_cached_server_data(
        self, server: dict[str, Any], display_rank: int | None
    ) -> None:
        """Display cached server data immediately."""
        self._last_display_rank = display_rank
        distance_text = self.distance_calculator.calculate_and_format_distance(server)
        self.distance_label.setText(distance_text)

        if self.display_manager:
            self.display_manager.update_server_display(server, display_rank)
        if self._current_selected_server_full_data and self.save_server_button:
            self.favorites_manager.update_favorite_button_state(
                self.save_server_button, self._current_selected_server_full_data
            )
            self._apply_favorite_style(self._current_selected_server_full_data)

    def _update_favorite_button(self, server: dict[str, Any]) -> None:
        """Update favorite button state and apply style."""
        if self.save_server_button:
            self.favorites_manager.update_favorite_button_state(
                self.save_server_button, server
            )
        self._apply_favorite_style(server)

    def _should_refresh_server_cache(self, server_id: str) -> bool:
        """Check if server cache should be refreshed based on TTL."""
        if not server_id:
            return True

        last_refresh = self._cache.get_server_info(server_id) or 0
        ttl = pref_int(self.preferences_controller, "server_info_cache_ttl", 60)
        if time.time() - last_refresh < ttl:
            remaining = ttl - (time.time() - last_refresh)
            logger.debug(
                "Skipping A2S refresh for %s (Cache valid for %.1fs)",
                server_id,
                remaining,
            )
            return False
        return True

    def _reset_mod_query_buttons(self) -> None:
        """Restore query button state after invalidating in-flight queries."""
        self._mod_section._set_query_buttons_state(True)
        if self.find_mods_button:
            self.find_mods_button.setText("\U0001f50d " + _("Find Mods"))
        self.a2s_lock_state_changed.emit(False)

    def _start_server_update_worker(
        self, server: dict[str, Any], display_rank: int | None
    ) -> None:
        """Start background worker to update server data."""
        self._update_sequence += 1
        seq = self._update_sequence
        # Deep-enough copy: the worker mutates the dict (and its nested
        # "details") on a background thread while the GUI keeps reading the
        # live selection — they must not share mutable state.
        worker_server = dict(
            server,
            _update_sequence=seq,
            details=dict(details_of(server)),
        )
        worker = Worker(
            self._update_server_worker,
            server=worker_server,
            display_rank=display_rank,
            name="Update Server Details",
        )
        worker.signals.result.connect(self._on_server_update_finished, Qt.ConnectionType.UniqueConnection)  # type: ignore[call-arg]
        worker.signals.error.connect(
            lambda error_tuple, _seq=seq: (
                self._on_server_update_error(error_tuple)
                if _seq == self._update_sequence
                else None
            ),
            Qt.ConnectionType.UniqueConnection,  # type: ignore[call-arg]
        )
        self.a2s_lock_state_changed.emit(True)

        thread_pool: QThreadPool | None = QThreadPool.globalInstance()
        if thread_pool is not None:
            thread_pool.start(worker)
        else:
            logger.critical("Could not get global QThreadPool instance")
            self.a2s_lock_state_changed.emit(False)
            self._enable_buttons_after_update()

    def _update_server_worker(
        self, server: dict[str, Any], display_rank: int | None, **_kwargs: Any
    ) -> dict[str, Any]:
        """Update server data in background worker."""
        try:
            force_refresh = bool(server.pop("_force_refresh", False))
            server = self.data_refresher.refresh_server_data_if_needed(server)
            distance_text = self.distance_calculator.calculate_and_format_distance(
                server
            )
            server["_distance_text"] = distance_text
            server = self.mod_query_service.query_and_store_server_mods(
                server, force_refresh=force_refresh
            )
            server["_display_rank"] = display_rank
            return server
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            ConnectionError,
        ) as e:  # pylint: disable=broad-exception-caught
            raise ServerUpdateError(f"Failed to update server data: {e}") from e

    @Slot(dict)
    def _on_server_update_finished(self, server: dict[str, Any]) -> None:
        """Handle async server update completion."""
        sequence = server.pop("_update_sequence", 0)
        if sequence != self._update_sequence:
            logger.debug(
                f"Discarding stale server update (seq={sequence} vs "
                f"current={self._update_sequence})"
            )
            return

        try:
            display_rank = server.pop("_display_rank", None)
            self._last_display_rank = display_rank
            self._current_selected_server_full_data = server
            # Keep the controller's holder on the refreshed dict so actions
            # routed through it (favorite save) use the fresh data.
            self._controller.select_server(server)
            distance_text = server.pop("_distance_text", _("N/A"))

            server_name = server.get("name", "Unknown")
            # If A2S failed, the ping sentinel (9999) is set. Ensure the
            # status reflects the offline state even if it was overwritten
            # by a cached API response, before rendering the display.
            if server.get("ping") == 9999:
                server["status"] = "offline"
                server["data_stale"] = True
                logger.warning(
                    f"Server '{server_name}' is unreachable via A2S: "
                    f"displaying last known API data (status: Offline)"
                )
            elif str(server.get("status", "")).lower() == "offline":
                server["data_stale"] = True
                logger.warning(
                    f"Server '{server_name}' is unreachable via A2S: "
                    f"displaying last known API data (status: Offline)"
                )
            else:
                server["data_stale"] = False
                logger.info(f"Server '{server_name}' updated with fresh data.")

            if self.display_manager:
                self.display_manager.update_server_display(server, display_rank)
            self.distance_label.setText(distance_text)

            # Store final mod IDs for launch preparation. An empty or unknown
            # result clears the previous value: keeping it would inject another
            # server's (or an outdated) mod list into the launch fallback.
            mod_ids = details_of(server).get("modIds", server.get("modIds", []))
            self._final_mod_ids = mod_ids if mod_ids else None

            self._enable_buttons_after_update()

            # Update cache timestamp
            if server.get("id"):
                self._cache.set_server_info(str(server["id"]))

            server_id = server.get("id")
            if server_id and self.favorites_manager.is_server_favorited(server):
                self.server_manager_service.add_favorite_server(server)

                # Compare against the same mod list just stored for launch:
                # modIds only ever lives under details/mods, never top-level.
                new_mod_ids = (
                    {str(m) for m in mod_ids} if isinstance(mod_ids, list) else set()
                )
                old_mod_ids = self._cache.get_mods_cache(server_id)

                if new_mod_ids != old_mod_ids:
                    if self.mod_business_logic is not None:
                        self.mod_business_logic.invalidate_required_mods_cache()
                    self._cache.set_mods_cache(server_id, new_mod_ids)
                    logger.debug(f"Server {server_id} mods changed, cache invalidated")
                else:
                    logger.debug(
                        f"Server {server_id} mods unchanged, skipping cache invalidation"
                    )

            self.server_data_updated.emit(server)

            if self._current_selected_server_full_data and self.save_server_button:
                self.favorites_manager.update_favorite_button_state(
                    self.save_server_button, self._current_selected_server_full_data
                )
                self._apply_favorite_style(self._current_selected_server_full_data)
        except RuntimeError:
            # Widget already deleted (expected), or a mid-handler failure
            # skipped the remaining emission: keep the reason visible.
            logger.warning("Server update finished handler aborted", exc_info=True)

    @Slot(object)
    def _on_server_update_error(
        self, error_tuple: tuple[type, BaseException, Any]
    ) -> None:
        """Handle async server update error."""
        _exc_type, value, _tb = error_tuple
        logger.warning(f"Server update error callback: {value}")
        self._enable_buttons_after_update()
        # Mark server as offline on timeout/connection errors. The worker
        # wraps failures in ServerUpdateError, so unwrap the cause chain.
        cause: BaseException = value
        while cause.__cause__ is not None:
            cause = cause.__cause__
        if isinstance(cause, (TimeoutError, ConnectionError, OSError)):
            server = self._current_selected_server_full_data
            if server is not None:
                server["status"] = "offline"
                server["players"] = 0
                server["ping"] = 9999
                server["data_stale"] = True
                if self.display_manager:
                    self.display_manager.update_server_display(
                        server, self._last_display_rank
                    )
                self.server_data_updated.emit(server)
        try:
            sanitized_error = self._validator.sanitize_error_message(value)
            DialogFactory.warning(
                self,
                self.theme_manager,
                self.preferences_controller,
                _("Server Update Failed"),
                _("Failed to update server information.")
                + " "
                + _("Please try again.")
                + f"\n\n{_('Error: {}').format(sanitized_error)}",
            )
        except RuntimeError:
            pass  # Widget already deleted
