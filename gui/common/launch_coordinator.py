"""Launch Coordinator.

This module coordinates the game launch process, managing the interaction between
the embedded launch progress view and the game launcher service. It handles the
complete launch workflow from preparation to final game execution.
"""

import asyncio
import contextlib
from typing import Any

from PyQt6.QtCore import QObject, pyqtSignal

from core.async_runtime import AsyncRuntime
from core.controllers.launcher_controller import ILauncherController
from core.i18n import _
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.cancellation import CancellationToken
from core.utils.safe_logging import get_safe_logger

from .launch_progress_panel import LaunchProgressPanel

# Create a module-level logger
logger = get_safe_logger(__name__)


class LaunchSignals(QObject):
    """Signals emitted during the launch process."""

    progress_updated = pyqtSignal(str, int)
    status_updated = pyqtSignal(str)
    summary_updated = pyqtSignal(list, list)
    server_mods_updated = pyqtSignal(list)
    mod_progress_updated = pyqtSignal(object)  # ModProgress
    launch_ready = pyqtSignal(dict)
    launch_failed = pyqtSignal(str)
    launch_completed = pyqtSignal()
    game_launched = pyqtSignal()


class LaunchCoordinator:
    """Coordinates the game launch process using the embedded progress view."""

    def __init__(
        self,
        launcher_controller: ILauncherController,
        progress_view: LaunchProgressPanel,
    ):
        """Initialize the LaunchCoordinator."""
        self.launcher_controller = launcher_controller
        self.progress_view = progress_view
        self.signals = LaunchSignals()
        self.launch_params: dict[str, Any] | None = None
        self._launch_task: asyncio.Task[Any] | None = None
        self._final_launch_active = False
        self.cancellation_token: CancellationToken | None = None

        # Task tracking for cleanup
        self._active_tasks: set[asyncio.Task[Any]] = set()
        self.current_mod_statuses: dict[str, dict[str, Any]] = (
            {}
        )  # Store latest mod statuses
        # Track download statistics for summary
        self._server_name: str = ""
        self._server_address: str = ""
        self._total_mods: int = 0
        self._downloaded_mods: list[str] = []
        self._downloaded_size: int = 0

        self.signals.progress_updated.connect(self._on_progress_updated)
        self.signals.status_updated.connect(self._on_status_updated)
        self.signals.summary_updated.connect(self._on_summary_updated)
        self.signals.server_mods_updated.connect(self._on_server_mods_updated)
        self.signals.mod_progress_updated.connect(self._on_mod_progress_updated)
        self.signals.launch_ready.connect(self._on_launch_ready)
        self.signals.launch_failed.connect(self._on_launch_failed)
        self.signals.launch_completed.connect(self._on_launch_completed)
        self.signals.game_launched.connect(self._on_game_launched)

        self._server_data: dict[str, Any] | None = None

    def prepare_launch(
        self, server_data: dict[str, Any], force_mod_validation: bool = False
    ) -> None:
        """Prepare launch only (validation and setup, no game launch)."""
        server_name = server_data.get("name", _("Unknown"))
        self._server_data = server_data
        self.cancellation_token = CancellationToken()
        assert self.cancellation_token is not None

        # Store server info for summary
        self._server_name = server_name
        self._server_address = (
            f"{server_data.get('ip', _('Unknown'))}:"
            f"{server_data.get('port', _('Unknown'))}"
        )
        self._total_mods = 0
        self._downloaded_mods = []
        self._downloaded_size = 0

        self.progress_view.reset(server_name, self._server_address)
        self.progress_view.ensure_steam_status_before_mods()

        self._start_background_launch(
            server_data, force_mod_validation, self.cancellation_token
        )

    def _start_background_launch(
        self,
        server_data: dict[str, Any],
        force_mod_validation: bool,
        cancellation_token: CancellationToken,
    ) -> None:
        """Start launch preparation as an async task (or sync in tests)."""
        try:
            loop = asyncio.get_running_loop()
            self._launch_task = loop.create_task(
                self._launch_preparation_worker(
                    server_data, force_mod_validation, cancellation_token
                )
            )
        except RuntimeError:
            # No event loop running - submit to AsyncRuntime if available
            runtime = AsyncRuntime()
            if runtime.is_running():
                runtime.submit_coroutine(
                    self._launch_preparation_worker(
                        server_data=server_data,
                        force_mod_validation=force_mod_validation,
                        cancellation_token=cancellation_token,
                    )
                )
            else:
                logger.warning(
                    "AsyncRuntime not running, cannot start launch preparation"
                )
                self.signals.launch_failed.emit(_("Launch could not be started."))

    async def _launch_preparation_worker(
        self,
        server_data: dict[str, Any],
        force_mod_validation: bool,
        cancellation_token: CancellationToken,
    ) -> None:
        """Async launch preparation worker."""
        try:
            if cancellation_token.is_cancelled:
                self.signals.launch_failed.emit(_("Launch stopped by user."))
                return

            # Clear previous mod statuses
            self.current_mod_statuses.clear()

            # Log cache status for debugging
            if force_mod_validation:
                logger.info(
                    "Force Mod Verification enabled - bypassing cache and fetching fresh data from Steam Workshop"
                )
                self.signals.status_updated.emit(
                    _(
                        "Force verification: Bypassing cache, fetching fresh "
                        "data from Steam Workshop..."
                    )
                )
            else:
                logger.info("Using cached mod data when available for faster launch")

            if cancellation_token.is_cancelled:
                self.signals.launch_failed.emit(_("Launch stopped by user."))
                return

            # GameLaunchService handles mod validation internally
            self.signals.summary_updated.emit([], [])

            # Use GameLaunchService to prepare launch parameters WITHOUT executing launch
            # The final launch starts automatically once preparation completes:
            # the panel requests it as soon as launch_ready is emitted.
            try:
                # Create thread-safe callbacks that emit signals instead of direct UI updates
                def progress_callback(message: str, percentage: int) -> None:
                    self.signals.progress_updated.emit(message, percentage)

                def status_callback(message: str) -> None:
                    self.signals.status_updated.emit(message)

                def mod_progress_callback(progress: ModProgress) -> None:
                    self.signals.mod_progress_updated.emit(progress)

                # Call prepare_launch() with await instead of sync_from_async()
                launch_result = await self.launcher_controller.prepare_launch(
                    server_data=server_data,
                    force_mod_validation=force_mod_validation,
                    progress_callback=progress_callback,
                    status_callback=status_callback,
                    mod_progress_callback=mod_progress_callback,
                    cancellation_token=cancellation_token,
                )

                if launch_result.success:
                    # Emit the full launch parameters (includes all needed for execution)
                    launch_params_full = launch_result.launch_params or {}
                    self.signals.launch_ready.emit(launch_params_full)
                    self.signals.launch_completed.emit()
                else:
                    self.signals.launch_failed.emit(
                        launch_result.message or _("Launch preparation failed")
                    )

            except (
                Exception
            ) as e:  # pylint: disable=broad-exception-caught  # Launch boundary: any failure must reach launch_failed
                logger.error("Launch preparation failed: %s", e)
                self.signals.launch_failed.emit(
                    _("Launch preparation failed: {}").format(e)
                )

        except asyncio.CancelledError:
            # Task cancellation (loop path): still emit the terminal
            # signal so the panel leaves PREPARING, then propagate.
            self.signals.launch_failed.emit(_("Launch stopped by user."))
            raise
        except (
            Exception
        ) as e:  # pylint: disable=broad-exception-caught  # Launch boundary: any failure must reach launch_failed
            if cancellation_token.is_cancelled:
                self.signals.launch_failed.emit(_("Launch stopped by user."))
            else:
                self.signals.launch_failed.emit(
                    _("Launch preparation failed: {}").format(e)
                )

    def _on_progress_updated(self, message: str, percentage: int) -> None:
        """Forward launch progress updates to the progress view."""
        logger.info("[LaunchCoordinator] Progress: %s (%s%%)", message, percentage)
        self.progress_view.update_status(message, percentage)

    def _on_status_updated(self, message: str) -> None:
        """Forward status message updates to the progress view."""
        logger.info("[LaunchCoordinator] Status: %s", message)
        self.progress_view.update_status(message)

    def _on_summary_updated(
        self, mods_to_install: list[str], mods_to_update: list[str]
    ) -> None:
        """Forward the mod summary update to the progress view."""
        self.progress_view.update_summary(mods_to_install, mods_to_update)

    def _on_server_mods_updated(self, mods: list[dict[str, Any]]) -> None:
        # Add current statuses to mods data
        """Forward server mod list updates to the progress view."""
        for mod in mods:
            mod_id = mod["id"]
            if mod_id in self.current_mod_statuses:
                status_info = self.current_mod_statuses[mod_id]
                mod.update(
                    {
                        "status": status_info["status"],
                        "progress": status_info["progress"],
                        "current_size": status_info["current_size"],
                        "total_size": status_info["total_size"],
                    }
                )
        try:
            asyncio.get_running_loop()
            self._create_task(self.progress_view.update_server_mods_list(mods))
        except RuntimeError:
            # No running loop, skip update
            logger.warning("No running event loop, skipping server mods update")

    def _on_mod_progress_updated(self, event: ModProgress) -> None:
        """Forward per-mod progress updates to the progress view."""
        mod_id = event.mod_id
        status = event.status
        percent = event.percent
        current_size = event.downloaded
        total_size = event.total

        logger.info(
            "Mod progress update: %s - %s - %s%% - %s/%s",
            mod_id,
            status,
            percent,
            current_size,
            total_size,
        )
        # Store the latest status for this mod
        self.current_mod_statuses[mod_id] = {
            "status": status,
            "progress": percent,
            "current_size": current_size,
            "total_size": total_size,
        }
        # Track downloaded mods for summary
        if (
            percent >= 100
            and event.phase == ModDownloadPhase.COMPLETED
            and mod_id not in self._downloaded_mods
        ):
            self._downloaded_mods.append(mod_id)
            self._downloaded_size += total_size if total_size > 0 else 0
        try:
            asyncio.get_running_loop()
            self._create_task(self.progress_view.update_mod_progress(event))
        except RuntimeError:
            # No running loop, skip update
            logger.warning("No running event loop, skipping mod progress update")

    def _on_launch_ready(self, launch_params: Any) -> None:
        """Store launch parameters and display the launch summary."""
        logger.info(
            "Launch preparation is complete; starting the final launch "
            "automatically."
        )
        logger.info(
            "[LaunchCoordinator] Launch params keys: %s",
            list(launch_params.keys()) if launch_params else "None",
        )

        self.launch_params = launch_params
        if launch_params is None:
            return

        # Get mod information from launch_params
        mod_info = launch_params.get("mod_info", {})
        logger.info("[LaunchCoordinator] Mod info: %s", mod_info)

        total_mods = mod_info.get("total_mods", 0)
        already_installed = mod_info.get("already_installed", 0)
        updated_count = mod_info.get("updated_count", 0)
        updated_size = mod_info.get("updated_size", 0)

        logger.info(
            "[LaunchCoordinator] Mods summary: total=%s, installed=%s, updated=%s",
            total_mods,
            already_installed,
            updated_count,
        )

        # Show the detailed summary with real data, then mark ready
        self.progress_view.show_launch_summary(
            server_name=self._server_name,
            server_address=self._server_address,
            total_mods=total_mods,
            already_installed=already_installed,
            updated_count=updated_count,
            updated_size=updated_size,
            launch_params=launch_params,
        )
        self.progress_view.mark_ready()

    def _on_launch_failed(self, error_message: str) -> None:
        """Display the launch error in the progress view."""
        self.progress_view.show_error(error_message)

    def _on_game_launched(self) -> None:
        """Mark the game as launched in the progress view."""
        logger.info("LaunchCoordinator: Game launched successfully")
        self.launch_params = None
        self.progress_view.mark_game_launched()

    @staticmethod
    def _on_launch_completed() -> None:
        """Log the successful completion of the launch process."""
        logger.info("LaunchCoordinator: Launch process completed successfully")

    def _cleanup_task(self) -> None:
        """Cancel the async launch task if running."""
        if self._launch_task and not self._launch_task.done():
            self._launch_task.cancel()
        self._launch_task = None

        # Cancel all active tasks
        for task in self._active_tasks:
            if not task.done():
                task.cancel()
        self._active_tasks.clear()

    def _create_task(self, coro: Any) -> asyncio.Task[Any]:
        """Create and track an async task."""
        from core.utils.async_helpers import safe_create_task

        task = safe_create_task(coro)
        if task is None:
            raise RuntimeError("safe_create_task returned no task (no running loop)")
        self._active_tasks.add(task)
        task.add_done_callback(self._active_tasks.discard)
        return task

    def execute_final_launch(self, server_data: dict[str, Any] | None = None) -> None:
        """Execute the final game launch using the prepared parameters.

        Called automatically once launch preparation completes: Play DayZ
        is a one-step flow. ``server_data`` carries the freshest known
        selection so the launch can be refused when the server changed
        since preparation.
        """
        if self.launch_params:
            if self._final_launch_active:
                logger.info(
                    "Final launch already in progress, ignoring duplicate request"
                )
                return
            self._execute_final_launch(self.launch_params, server_data)
        else:
            self.progress_view.show_error(_("Launch parameters not available."))

    def disconnect_internal_signals(self) -> None:
        """Disconnect every internal signal wiring of this coordinator.

        Called when a newer coordinator replaces this one: late emissions
        from a still-queued worker must not reach the shared progress
        view. The plain ``cancel()`` path keeps the wiring intact so its
        terminal signal still resolves the panel.
        """
        connections = (
            (self.signals.progress_updated, self._on_progress_updated),
            (self.signals.status_updated, self._on_status_updated),
            (self.signals.summary_updated, self._on_summary_updated),
            (self.signals.server_mods_updated, self._on_server_mods_updated),
            (self.signals.mod_progress_updated, self._on_mod_progress_updated),
            (self.signals.launch_ready, self._on_launch_ready),
            (self.signals.launch_failed, self._on_launch_failed),
            (self.signals.launch_completed, self._on_launch_completed),
            (self.signals.game_launched, self._on_game_launched),
        )
        for signal, slot in connections:
            with contextlib.suppress(TypeError, RuntimeError):
                signal.disconnect(slot)

    def request_soft_cancel(self) -> None:
        """Ask preparation to stop after the current download finishes.

        Unlike ``cancel()``, the token stays usable: the in-progress
        mod download is monitored to completion (a download already
        started in the Steam client cannot be interrupted), then
        preparation aborts before any further mod or the final launch.
        """
        if self.cancellation_token:
            self.cancellation_token.request_soft_cancel()

    def cancel(self) -> None:
        """Cancel the current launch preparation."""
        if self.cancellation_token:
            self.cancellation_token.cancel()
        self._cleanup_task()
        self.launch_params = None

    def _execute_final_launch(
        self,
        launch_params: Any,  # pylint: disable=unused-argument
        server_data: dict[str, Any] | None = None,
    ) -> None:
        """Execute the final launch using GameLaunchService (async)."""
        # Note: launch_params is used via self.launch_params in do_launch
        # Prefer the freshest selection data over the prepare-time copy so
        # the launch-time match check sees current server state.
        effective_server_data = server_data or self._server_data or {}

        # Create thread-safe callbacks that emit signals instead of direct UI updates
        def progress_callback(message: str, percentage: int) -> None:
            self.signals.progress_updated.emit(message, percentage)

        def status_callback(message: str) -> None:
            self.signals.status_updated.emit(message)

        def mod_progress_callback(progress: ModProgress) -> None:
            self.signals.mod_progress_updated.emit(progress)

        # Launch as async task instead of sync_from_async()
        async def do_launch() -> None:
            try:
                result = await self.launcher_controller.launch_game(
                    server_data=effective_server_data,
                    prepared_launch_params=self.launch_params,
                    progress_callback=progress_callback,
                    status_callback=status_callback,
                    mod_progress_callback=mod_progress_callback,
                )
                if not result.success:
                    self.signals.launch_failed.emit(
                        result.message or _("Launch failed")
                    )
                else:
                    self.signals.game_launched.emit()
            except (
                Exception
            ) as e:  # pylint: disable=broad-exception-caught  # Launch boundary: any failure must reach launch_failed
                logger.error("Launch failed: %s", e)
                self.signals.launch_failed.emit(_("Launch failed: {}").format(e))
            finally:
                self._final_launch_active = False

        self._final_launch_active = True
        try:
            asyncio.get_running_loop()
            from core.utils.async_helpers import safe_create_task

            task = safe_create_task(do_launch())
            if task is not None:
                self._active_tasks.add(task)
                task.add_done_callback(self._active_tasks.discard)
            else:
                self._final_launch_active = False
                logger.error("Failed to start final launch (no running event loop)")
                self.signals.launch_failed.emit(_("Launch could not be started."))
        except RuntimeError:
            # No running loop - submit to AsyncRuntime if available
            runtime = AsyncRuntime()
            if runtime.is_running():
                runtime.submit_coroutine(do_launch)
            else:
                self._final_launch_active = False
                logger.warning("AsyncRuntime not running, cannot start final launch")
                self.signals.launch_failed.emit(_("Launch could not be started."))
