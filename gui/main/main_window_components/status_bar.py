"""Status bar management for the main window.

This module owns the status bar manager, including Steam status
indicators, periodic updates, and async-safe task handling.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QLabel, QProgressBar, QStatusBar

from core.config.default_config import DefaultConfig
from core.i18n import _
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.utils.async_helpers import safe_create_task
from core.utils.safe_logging import get_safe_logger
from core.utils.signal_manager import SignalManager
from core.utils.thread_safe_flag import ThreadSafeFlag
from gui.common._background_tasks import schedule_and_track
from gui.theme.colors import current_palette

logger = get_safe_logger(__name__)
_BUSY_FRAMES: tuple[str, ...] = (
    "\u280b",
    "\u2819",
    "\u2839",
    "\u2838",
    "\u283c",
    "\u2834",
    "\u2826",
    "\u2827",
    "\u2807",
    "\u280f",
)
_BUSY_INTERVAL_MS: int = 80


class StatusBarManager(QObject):
    """Manages the main window status bar with Steam status indicators.

    Handles display of Steam client status and connection status in the main window's
    status bar, with periodic updates and proper async handling.

    Args:
        steam_integration_service: Service for querying Steam client status.

    """

    # Emitted when Steam services reachability flips (True = reachable).
    # Consumers use it to toggle the degraded-mode banner and Steam-dependent
    # actions (game launch, mod downloads).
    availability_changed = pyqtSignal(bool)

    def __init__(
        self,
        steam_integration_service: ISteamIntegrationService,
        thread_monitor: Any = None,
        servers_cache_service: Any = None,
        cache_service: Any = None,
        **kwargs: Any,
    ) -> None:
        """Initialize the status bar manager."""
        super().__init__()
        self.steam_integration_service = steam_integration_service
        self.thread_monitor = thread_monitor
        self.servers_cache_service = (
            servers_cache_service or cache_service or kwargs.get("servers_cache")
        )
        self.status_timer = QTimer(self)
        self.steam_status_icon_label: QLabel | None = None
        self.steam_status_text_label: QLabel | None = None
        self.steam_connection_status_icon_label: QLabel | None = None
        self.steam_connection_status_text_label: QLabel | None = None

        self._steam_connected: bool | None = None
        self._services_available: bool | None = None
        self._is_shutting_down: bool = False
        # Thread-safe guard (AP #9): claimed via atomic get_and_set.
        self._update_in_progress_flag = ThreadSafeFlag()
        self._pending_tasks: list[asyncio.Task[None]] = []

        # Long-operation indicator (spinner + message) in the status bar.
        self._busy_label: QLabel | None = None
        self._busy_message_label: QLabel | None = None
        self._busy_timer: QTimer | None = None
        self._busy_frame_index: int = 0
        self._busy_depth: int = 0  # re-entrancy counter

        # Server count indicator: total loaded + currently filtered count.
        self._server_address_label: QLabel | None = None
        self._server_count_label: QLabel | None = None

        # Mod count indicator: required mods for the selected server.
        self._mod_count_label: QLabel | None = None
        self._mod_update_count_label: QLabel | None = None

        # Worker count indicator: active background workers.
        self._worker_count_label: QLabel | None = None
        self._workers_label: QLabel | None = None
        self._worker_label: QLabel | None = None

        # Cache freshness indicator: age of the cached server list.
        self._cache_freshness_label: QLabel | None = None
        self._cache_age_label: QLabel | None = None
        self._cache_status_label: QLabel | None = None
        self._cache_label: QLabel | None = None

        self._worker_refresh_timer: QTimer | None = None
        self._cache_refresh_timer: QTimer | None = None
        self._cache_key: str | None = None

    @property
    def _update_in_progress(self) -> bool:
        """Get the update-in-progress guard (thread-safe)."""
        return self._update_in_progress_flag.value

    @_update_in_progress.setter
    def _update_in_progress(self, value: bool) -> None:
        """Set the update-in-progress guard (thread-safe)."""
        self._update_in_progress_flag.value = value

    def setup_status_bar(self, status_bar: QStatusBar) -> None:
        """Populate the given status bar with the Steam status indicators."""
        # The application manages window resizing itself (custom title bar
        # in frameless mode, OS borders otherwise), so the status bar's own
        # size grip is disabled.
        status_bar.setSizeGripEnabled(False)

        # DayZQt connection status (leftmost)
        self.steam_connection_status_icon_label = QLabel()
        self.steam_connection_status_icon_label.setTextFormat(Qt.TextFormat.RichText)
        self.steam_connection_status_icon_label.setAlignment(
            Qt.AlignmentFlag.AlignVCenter
        )
        self.steam_connection_status_text_label = QLabel(
            _("Checking Steam connection...")
        )
        self.steam_connection_status_text_label.setTextFormat(Qt.TextFormat.RichText)
        status_bar.addPermanentWidget(self.steam_connection_status_icon_label)
        status_bar.addPermanentWidget(self.steam_connection_status_text_label)

        # Separator + Steam client status
        status_bar.addPermanentWidget(QLabel(" | "))
        self.steam_status_icon_label = QLabel()
        self.steam_status_icon_label.setTextFormat(Qt.TextFormat.RichText)
        self.steam_status_icon_label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.steam_status_text_label = QLabel(_("Checking Steam status..."))
        self.steam_status_text_label.setTextFormat(Qt.TextFormat.RichText)
        status_bar.addPermanentWidget(self.steam_status_icon_label)
        status_bar.addPermanentWidget(self.steam_status_text_label)

        # Server address indicator: IP:port of the selected server.
        status_bar.addPermanentWidget(QLabel(" | "))
        self._server_address_label = QLabel("\U0001f310 " + _("Address: \u2014"))
        self._server_address_label.setToolTip(
            _(
                "IP address and port of the currently selected server.\n"
                "Select a server in the browser to see its address."
            )
        )
        status_bar.addPermanentWidget(self._server_address_label)

        # Mod count indicator: required mods for the selected server.
        status_bar.addPermanentWidget(QLabel(" | "))
        self._mod_count_label = QLabel("\U0001f9e9 " + _("Mods: \u2014"))
        self._mod_count_label.setToolTip(
            _(
                "Number of mods required by the selected server.\n"
                "Select a server in the browser to see its mod count."
            )
        )
        status_bar.addPermanentWidget(self._mod_count_label)

        # Server count indicator: filtered/total servers.
        status_bar.addPermanentWidget(QLabel(" | "))
        self._server_count_label = QLabel("\U0001f4ca " + _("Servers: \u2014"))
        self._server_count_label.setToolTip(
            _(
                "Number of servers displayed / total loaded.\n"
                "Use filters to narrow the list."
            )
        )
        status_bar.addPermanentWidget(self._server_count_label)

        # Mod update count indicator: mods needing update for the selected server.
        status_bar.addPermanentWidget(QLabel(" | "))
        self._mod_update_count_label = QLabel("\U0001f504 " + _("Updates: \u2014"))
        self._mod_update_count_label.setToolTip(
            _(
                "Number of mods that need to be updated for the selected server.\n"
                "Select a server in the browser to see its update count."
            )
        )
        status_bar.addPermanentWidget(self._mod_update_count_label)

        # Worker count indicator: active background workers.
        status_bar.addPermanentWidget(QLabel(" | "))
        self._worker_count_label = QLabel("\u2699 " + _("Workers: 0"))
        self._worker_count_label.setToolTip(
            _("Number of background workers currently active.")
        )
        status_bar.addPermanentWidget(self._worker_count_label)
        self._workers_label = self._worker_count_label
        self._worker_label = self._worker_count_label

        # Cache freshness indicator: age of the cached server list.
        status_bar.addPermanentWidget(QLabel(" | "))
        self._cache_freshness_label = QLabel("\U0001f5c4 " + _("Cache: \u2014"))
        self._cache_freshness_label.setToolTip(
            _("Age of the cached server list (freshness).")
        )
        status_bar.addPermanentWidget(self._cache_freshness_label)
        self._cache_age_label = self._cache_freshness_label
        self._cache_status_label = self._cache_freshness_label
        self._cache_label = self._cache_freshness_label

        # Long-operation indicator (hidden by default, shown by begin_busy/end_busy).
        self._busy_label = QLabel("")
        self._busy_message_label = QLabel("")
        self._busy_label.setVisible(False)
        self._busy_message_label.setVisible(False)
        status_bar.addPermanentWidget(self._busy_label)
        status_bar.addPermanentWidget(self._busy_message_label)

        # Global download progress indicator (hidden by default).
        self._download_progress_bar = QProgressBar()
        self._download_progress_bar.setVisible(False)
        self._download_progress_bar.setMaximumWidth(200)
        self._download_progress_bar.setRange(0, 100)
        self._download_progress_bar.setValue(0)
        self._download_progress_label = QLabel("")
        self._download_progress_label.setVisible(False)
        status_bar.addPermanentWidget(self._download_progress_label)
        status_bar.addPermanentWidget(self._download_progress_bar)
        self._download_count = 0
        self._download_total = 0

        # Periodic worker-count refresh.
        self._worker_refresh_timer = QTimer(self)
        self._worker_refresh_timer.setInterval(1000)
        self._worker_refresh_timer.timeout.connect(self._refresh_worker_count)
        self._worker_refresh_timer.start()

        if self.thread_monitor is not None:
            with contextlib.suppress(Exception):
                self.thread_monitor.worker_count_changed.connect(
                    self.update_worker_count
                )

        # Retry timer for the initial status checks: a plain QTimer instance
        # (not QTimer.singleShot) so tests patching the static singleShot
        # cannot turn the retry into synchronous recursion.
        self._status_retry_timer = QTimer(self)
        self._status_retry_timer.setSingleShot(True)
        self._status_retry_timer.setInterval(10)
        self._status_retry_timer.timeout.connect(self._schedule_status_checks)
        QTimer.singleShot(0, self._schedule_status_checks)
        self.status_timer.timeout.connect(
            lambda: QTimer.singleShot(0, self.update_all_status)
        )
        self.status_timer.start(DefaultConfig.STATUS_UPDATE_INTERVAL)

    def _schedule_status_checks(self) -> None:
        """Schedule async status checks when event loop is available."""
        if self._is_shutting_down:
            return
        coro = self._perform_initial_status_checks()
        try:
            schedule_and_track(coro, name="initial_status_checks")
            self._status_retry_timer.stop()
        except RuntimeError:
            coro.close()
            self._status_retry_timer.start()

    async def _perform_initial_status_checks(self) -> None:
        """Perform initial checks for static status and cache results."""
        connected = await self.steam_integration_service.is_steam_connected()
        self._steam_connected = connected
        self._update_services_availability(connected)
        self._update_cached_steam_connection_status()

    @property
    def services_available(self) -> bool | None:
        """Last known Steam services reachability (None until first check)."""
        return self._services_available

    def _update_services_availability(self, available: bool) -> None:
        """Store the reachability state and emit ``availability_changed`` on flips."""
        if self._services_available != available:
            self._services_available = available
            self.availability_changed.emit(available)

    def update_all_status(self) -> None:
        """Update all status displays."""
        self.update_steam_status()

    def update_server_address(self, ip: str, port: int | str) -> None:
        """Update the server address indicator.

        Args:
            ip: Server IP address.
            port: Server port number.

        """
        if self._server_address_label is None:
            return
        if ip and port:
            self._server_address_label.setText(
                "\U0001f310 " + _("Address: {}").format(f"{ip}:{port}")
            )
        else:
            self._server_address_label.setText("\U0001f310 " + _("Address: \u2014"))

    def clear_server_address(self) -> None:
        """Reset the server address indicator to its default state."""
        if self._server_address_label is None:
            return
        self._server_address_label.setText("\U0001f310 " + _("Address: \u2014"))

    def update_mod_count(self, count: int) -> None:
        """Update the mod count indicator for the selected server.

        Args:
            count: Number of mods required by the selected server.

        """
        if self._mod_count_label is None:
            return
        if count > 0:
            self._mod_count_label.setText("\U0001f9e9 " + _("Mods: {}").format(count))
            self._mod_count_label.setToolTip(
                _("{} mod(s) required by the selected server.\n").format(count)
                + _("Install missing mods from the server mods panel.")
            )
        else:
            self._mod_count_label.setText("\U0001f9e9 " + _("Mods: 0"))
            self._mod_count_label.setToolTip(
                _("The selected server requires no mods (vanilla).")
            )

    def clear_mod_count(self) -> None:
        """Reset the mod count indicator to its default state (no server selected)."""
        if self._mod_count_label is None:
            return
        self._mod_count_label.setText("\U0001f9e9 " + _("Mods: \u2014"))
        self._mod_count_label.setToolTip(
            _(
                "Number of mods required by the selected server.\n"
                "Select a server in the browser to see its mod count."
            )
        )

    def update_server_count(self, filtered_count: int, total_count: int) -> None:
        """Update the server count indicator.

        Args:
            filtered_count: Number of servers currently displayed.
            total_count: Total number of servers loaded.

        """
        if self._server_count_label is None:
            return
        if total_count > 0:
            self._server_count_label.setText(
                "\U0001f4ca " + _("Servers: {}/{}").format(filtered_count, total_count)
            )
            self._server_count_label.setToolTip(
                _("{} server(s) displayed out of {} total.\n").format(
                    filtered_count, total_count
                )
                + _("Use filters to narrow the list.")
            )
        else:
            self._server_count_label.setText("\U0001f4ca " + _("Servers: 0"))
            self._server_count_label.setToolTip(
                _("No servers loaded.\nCheck your server source configuration.")
            )

    def clear_server_count(self) -> None:
        """Reset the server count indicator to its default state."""
        if self._server_count_label is None:
            return
        self._server_count_label.setText("\U0001f4ca " + _("Servers: \u2014"))
        self._server_count_label.setToolTip(
            _(
                "Number of servers displayed / total loaded.\n"
                "Use filters to narrow the list."
            )
        )

    def update_mod_update_count(self, count: int) -> None:
        """Update the mod update count indicator for the selected server.

        Args:
            count: Number of mods needing update for the selected server.

        """
        if self._mod_update_count_label is None:
            return
        if count > 0:
            self._mod_update_count_label.setText(
                "\U0001f504 " + _("Updates: {}").format(count)
            )
            self._mod_update_count_label.setToolTip(
                _("{} mod(s) need to be updated for the selected server.\n").format(
                    count
                )
                + _("Click 'Update Required Mods' to download them.")
            )
        else:
            self._mod_update_count_label.setText("\U0001f504 " + _("Updates: 0"))
            self._mod_update_count_label.setToolTip(
                _("All mods for the selected server are up to date.")
            )

    def clear_mod_update_count(self) -> None:
        """Reset the mod update count indicator to its default state."""
        if self._mod_update_count_label is None:
            return
        self._mod_update_count_label.setText("\U0001f504 " + _("Updates: \u2014"))
        self._mod_update_count_label.setToolTip(
            _(
                "Number of mods that need to be updated for the selected server.\n"
                "Select a server in the browser to see its update count."
            )
        )

    def _refresh_worker_count(self) -> None:
        """Poll the signal manager and update the worker count label.

        Delegates to ``ThreadMonitor`` when available so the label (and its
        tooltip) is only touched when the count actually changes; this avoids
        dismissing an in-flight tooltip on every tick.
        """
        if self.thread_monitor is not None:
            try:
                self.thread_monitor.update()
                return
            except Exception:
                pass
        try:
            count = SignalManager().active_worker_count()
        except Exception:
            count = 0
        if getattr(self, "_last_worker_count", None) != count:
            self._last_worker_count = count
            self.update_worker_count(count)

    def begin_download(self, total: int = 0) -> None:
        """Show the global download progress bar.

        Args:
            total: Total number of mods to download. If 0, shows indeterminate.

        """
        self._download_total = max(0, total)
        self._download_count = 0
        if self._download_total > 0:
            self._download_progress_bar.setRange(0, self._download_total)
        else:
            self._download_progress_bar.setRange(0, 0)
        self._download_progress_bar.setValue(0)
        self._download_progress_label.setText(_("Downloading..."))
        self._download_progress_label.setVisible(True)
        self._download_progress_bar.setVisible(True)

    def update_download_progress(self, done: int, total: int | None = None) -> None:
        """Update the global download progress bar.

        Args:
            done: Number of mods downloaded so far.
            total: Total number of mods (optional, updates total if provided).

        """
        if total is not None:
            self._download_total = max(0, total)
            if self._download_total > 0:
                self._download_progress_bar.setRange(0, self._download_total)
            else:
                self._download_progress_bar.setRange(0, 0)
        self._download_count = max(0, done)
        self._download_progress_bar.setValue(self._download_count)
        if self._download_total > 0:
            self._download_progress_label.setText(
                _("Downloading: {}/{}").format(
                    self._download_count, self._download_total
                )
            )

    def end_download(self) -> None:
        """Hide the global download progress bar."""
        self._download_progress_bar.setVisible(False)
        self._download_progress_label.setVisible(False)
        self._download_count = 0
        self._download_total = 0

    def update_worker_count(self, count: int) -> None:
        """Update the worker count indicator.

        Args:
            count: Number of active background workers.

        """
        for label in (
            self._worker_count_label,
            self._workers_label,
            self._worker_label,
        ):
            if label is not None:
                label.setText("\u2699 " + _("Workers: {}").format(count))
                label.setToolTip(
                    _("{} background worker(s) currently active.").format(count)
                )

    def update_workers(self, count: int) -> None:
        """Alias for :meth:`update_worker_count`."""
        self.update_worker_count(count)

    def set_worker_count(self, count: int) -> None:
        """Alias for :meth:`update_worker_count`."""
        self.update_worker_count(count)

    def clear_worker_count(self) -> None:
        """Reset the worker count indicator to its default state."""
        self.update_worker_count(0)

    def update_cache_freshness(self, age_seconds: int | None) -> None:
        """Update the cache freshness indicator.

        Args:
            age_seconds: Age of the cached server list in seconds, or
                ``None`` when no cache is available.

        """
        if age_seconds is None:
            text = "\U0001f5c4 " + _("Cache: \u2014")
        else:
            try:
                age = int(age_seconds)
            except (TypeError, ValueError):
                age = 0
            text = "\U0001f5c4 " + _("Cache: {}s").format(age)
        for label in (
            self._cache_freshness_label,
            self._cache_age_label,
            self._cache_status_label,
            self._cache_label,
        ):
            if label is not None:
                label.setText(text)
                if age_seconds is None:
                    label.setToolTip(_("No cached server list available."))
                else:
                    label.setToolTip(
                        _("Cached server list is {} second(s) old.").format(age_seconds)
                    )

    def update_cache_age(self, age_seconds: int | None) -> None:
        """Alias for :meth:`update_cache_freshness`."""
        self.update_cache_freshness(age_seconds)

    def update_cache_status(self, age_seconds: int | None) -> None:
        """Alias for :meth:`update_cache_freshness`."""
        self.update_cache_freshness(age_seconds)

    def set_cache_freshness(self, age_seconds: int | None) -> None:
        """Alias for :meth:`update_cache_freshness`."""
        self.update_cache_freshness(age_seconds)

    def set_cache_key(self, cache_key: str | None) -> None:
        """Store the cache key used for freshness lookups."""
        self._cache_key = cache_key

    def refresh_cache_freshness(self) -> None:
        """Refresh the cache freshness indicator from the cache service."""
        if self.servers_cache_service is None or self._cache_key is None:
            return
        try:
            age = self.servers_cache_service.get_cache_age(self._cache_key)
        except Exception:
            age = None
        self.update_cache_freshness(age)

    def clear_cache_freshness(self) -> None:
        """Reset the cache freshness indicator to its default state."""
        self.update_cache_freshness(None)

    def _colored_status(self, prefix: str, status: str, color: str) -> str:
        """Build an HTML string with prefix in default color and status colored.

        Args:
            prefix: The unstyled prefix (e.g. "Steam: ", "DayZQt: ").
            status: The status word to color (e.g. "Running", "Online").
            color: Hex color for the status word.

        Returns:
            An HTML string suitable for a QLabel with RichText format.

        """
        return f'{prefix}<span style="color:{color}">{status}</span>'

    @staticmethod
    def _set_colored_icon(label: QLabel, color: str, char: str) -> None:
        """Set a colored text character as the icon for a status label.

        Args:
            label: The QLabel to update.
            color: Hex color for the icon character.
            char: Unicode character to display (e.g. '\u2713' for check, '\u274c' for cross).

        """
        label.setText(f'<span style="color:{color}">{char}</span>')

    def update_steam_status(self) -> None:
        """Update the Steam status display using async-safe queue."""
        if not self.steam_status_icon_label or not self.steam_status_text_label:
            return
        # Atomic test-and-set: either we claim the guard or an update
        # is already running — no interleave window between check and
        # claim.
        if self._update_in_progress_flag.get_and_set(True):
            return
        if not self._is_shutting_down:
            QTimer.singleShot(0, self._async_update_steam_status_safe)
        else:
            self._update_in_progress_flag.value = False

    def _async_update_steam_status_safe(self) -> None:
        """Safely execute async Steam status update without qasync conflicts."""
        if self._is_shutting_down:
            self._update_in_progress = False
            return
        coro = self._async_update_steam_status()
        try:
            task = safe_create_task(coro)
        except RuntimeError as e:
            coro.close()
            error_msg = str(e).lower()
            if "cannot enter into task" in error_msg or "another task" in error_msg:
                logger.debug(
                    "Skipping Steam status update: task already in progress (qasync conflict)"
                )
            else:
                logger.warning(f"Failed to create Steam status update task: {e}")
            self._update_in_progress = False
            return
        if task is None:
            coro.close()
            self._update_in_progress = False
            return
        self._pending_tasks.append(task)
        task.add_done_callback(
            lambda t: (
                self._pending_tasks.remove(t) if t in self._pending_tasks else None
            )
        )

    async def _async_update_steam_status(self) -> None:
        """Async helper for updating Steam status."""
        try:
            if not self.steam_status_icon_label or not self.steam_status_text_label:
                return
            palette = current_palette()
            connected = await self.steam_integration_service.is_steam_connected()
            if connected != self._steam_connected:
                self._steam_connected = connected
                self._update_cached_steam_connection_status()
            self._update_services_availability(connected)
            if await self.steam_integration_service.is_steam_running():
                self.steam_status_text_label.setText(
                    self._colored_status(
                        "Steam: ", _("Running"), palette.TEXT_COLOR_GREEN
                    )
                )
                self._set_colored_icon(
                    self.steam_status_icon_label, palette.TEXT_COLOR_GREEN, "\u2713"
                )
                self.steam_status_text_label.setToolTip(
                    _(
                        "Steam client is running.\n"
                        "• Steam client process detected (steamwebhelper)\n"
                        "• Ready for game launches and workshop downloads\n"
                        "• Game overlay and achievements available"
                    )
                )
            else:
                self.steam_status_text_label.setText(
                    self._colored_status(
                        "Steam: ", _("Not Running"), palette.TEXT_COLOR_RED
                    )
                )
                self._set_colored_icon(
                    self.steam_status_icon_label, palette.TEXT_COLOR_RED, "\u274c"
                )
                self.steam_status_text_label.setToolTip(
                    _(
                        "Steam client is not running.\n"
                        "• Start Steam to enable game launches and workshop downloads\n"
                        "• Some features may be unavailable"
                    )
                )
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
        ) as e:
            logger.error(f"Error updating Steam status: {e}", exc_info=True)
        finally:
            self._update_in_progress = False

    def _update_cached_steam_connection_status(self) -> None:
        """Update the Steam connection status display using cached value."""
        if (
            not self.steam_connection_status_icon_label
            or not self.steam_connection_status_text_label
        ):
            return
        palette = current_palette()
        if self._steam_connected:
            self.steam_connection_status_text_label.setText(
                self._colored_status("DayZQt: ", _("Online"), palette.TEXT_COLOR_GREEN)
            )
            self._set_colored_icon(
                self.steam_connection_status_icon_label,
                palette.TEXT_COLOR_GREEN,
                "\u2713",
            )
            self.steam_connection_status_text_label.setToolTip(
                _(
                    "Connected to Steam services.\n"
                    "• Internet connectivity to Steam verified\n"
                    "• Workshop API available\n"
                    "• Server browsing functional"
                )
            )
        else:
            self.steam_connection_status_text_label.setText(
                self._colored_status("DayZQt: ", _("Offline"), palette.TEXT_COLOR_RED)
            )
            self._set_colored_icon(
                self.steam_connection_status_icon_label,
                palette.TEXT_COLOR_RED,
                "\u274c",
            )
            self.steam_connection_status_text_label.setToolTip(
                _(
                    "Cannot reach Steam services.\n"
                    "• Check internet connection\n"
                    "• Steam services may be unavailable\n"
                    "• Workshop downloads may fail"
                )
            )

    def cleanup(self) -> None:
        """Clean up resources, stopping the status update timer."""
        self._is_shutting_down = True
        if hasattr(self, "status_timer") and self.status_timer:
            self.status_timer.stop()
        if hasattr(self, "_status_retry_timer"):
            self._status_retry_timer.stop()
        if self._busy_timer is not None:
            self._busy_timer.stop()
            self._busy_timer = None
        if self._worker_refresh_timer is not None:
            self._worker_refresh_timer.stop()
            self._worker_refresh_timer = None
        if self._cache_refresh_timer is not None:
            self._cache_refresh_timer.stop()
            self._cache_refresh_timer = None
        for task in self._pending_tasks:
            if not task.done():
                task.cancel()
        self._pending_tasks.clear()

    def begin_busy(self, message: str | None = None) -> None:
        """Show the spinner and a status message in the status bar.

        Re-entrant: each ``begin_busy`` must be matched with an ``end_busy``.
        The spinner stays visible as long as the depth is > 0.

        Args:
            message: Text shown next to the spinner (e.g. "Updating mods...").

        """
        if self._is_shutting_down or self._busy_label is None:
            return
        self._busy_depth += 1
        if self._busy_message_label is not None:
            self._busy_message_label.setText(
                message if message is not None else _("Working...")
            )
            self._busy_message_label.setVisible(True)
        self._busy_label.setText(_BUSY_FRAMES[0])
        self._busy_label.setVisible(True)
        if self._busy_timer is None:
            timer = QTimer(self)
            timer.setInterval(_BUSY_INTERVAL_MS)
            timer.timeout.connect(self._advance_busy_frame)
            self._busy_timer = timer
        if not self._busy_timer.isActive():
            self._busy_frame_index = 0
            self._busy_timer.start()

    def end_busy(self) -> None:
        """Decrement the busy counter and hide the spinner when it reaches 0.

        Safe to call more times than ``begin_busy`` (depth is clamped to 0).
        """
        if self._busy_depth <= 0:
            return
        self._busy_depth -= 1
        if not self._busy_depth:
            if self._busy_timer is not None:
                self._busy_timer.stop()
            if self._busy_label is not None:
                self._busy_label.setVisible(False)
                self._busy_label.setText("")
            if self._busy_message_label is not None:
                self._busy_message_label.setVisible(False)
                self._busy_message_label.setText("")

    def set_busy_message(self, message: str) -> None:
        """Update the message shown next to the spinner (no-op if not busy)."""
        if self._is_shutting_down or self._busy_message_label is None:
            return
        if self._busy_depth <= 0:
            return
        self._busy_message_label.setText(message)

    def _advance_busy_frame(self) -> None:
        """Rotate the spinner frame. Called by the busy QTimer."""
        if self._busy_label is None:
            return
        self._busy_frame_index = (self._busy_frame_index + 1) % len(_BUSY_FRAMES)
        self._busy_label.setText(_BUSY_FRAMES[self._busy_frame_index])
