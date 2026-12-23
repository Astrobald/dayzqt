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

import asyncio
import contextlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import QDialog, QMessageBox, QWidget

from core.i18n import _, ngettext
from core.interfaces.infrastructure_interfaces import IAsyncRuntime
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.interfaces.mod_management_interface import IModManagementController
from core.utils.safe_logging import get_safe_logger
from gui.common.background_tasks import background_tasks
from gui.common.dialog_factory import DialogFactory
from gui.common.gui_bridge_service import GUIBridgeService
from gui.common.gui_thread_safe import gui_thread_safe, marshal_to_gui_thread

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QProgressDialog

    from core.interfaces.mod_interfaces import (
        IForceUpdateService,
        IModLockService,
    )

from .cleanup_fetch_state import CleanupFetchState

logger = get_safe_logger(__name__)


class ModOperationsHandler:
    """Handles mod-related menu operations.

    Manages force update and cleanup operations for installed mods.

    Args:
        mod_management_controller: Controller for mod management operations.
        mod_lock_service: Service for managing operation locks.
        append_log: Callback to append log messages.
        gui_bridge_service: Service for showing GUI dialogs.
        mod_management_facade: Facade for mod management operations.
        mod_metadata_provider: Service for mod metadata.
        mod_business_logic_service: Service for mod business logic.
        cache_manager_service: Optional service for clearing cache timestamps.
        status_bar_manager: Optional service for status bar updates.
        application_context: Optional application context.
        theme_manager: Optional theme manager.
        force_update_service: Optional service for force update operations.

    """

    _theme_manager: Any
    MAX_CLEANUP_RETRIES = 3

    def __init__(
        self,
        mod_management_controller: IModManagementController,
        mod_lock_service: IModLockService,
        append_log: Callable[[str], None],
        gui_bridge_service: GUIBridgeService,
        async_runtime: IAsyncRuntime,
        mod_management_facade: Any = None,
        mod_metadata_provider: IModMetadataProvider | None = None,
        mod_business_logic_service: Any = None,
        cache_manager_service: Any = None,
        status_bar_manager: Any = None,
        application_context: Any = None,
        theme_manager: Any = None,
        force_update_service: IForceUpdateService | None = None,
        preferences_controller: Any = None,
        steam_integration_service: Any = None,
        launcher_controller: Any = None,
    ) -> None:
        """Initialize the ModOperationsHandler."""
        self._mod_management_controller = mod_management_controller
        self._mod_lock_service = mod_lock_service
        self._append_log = append_log
        self._gui_bridge_service = gui_bridge_service
        self._async_runtime = async_runtime
        self._mod_management_facade = mod_management_facade
        self._mod_metadata_provider = mod_metadata_provider
        self._mod_business_logic_service = mod_business_logic_service
        self._cache_manager_service = cache_manager_service
        self._status_bar_manager = status_bar_manager
        self._application_context = application_context
        self._theme_manager = theme_manager
        self._force_update_service = force_update_service
        self._preferences_controller = preferences_controller
        self._steam_integration_service = steam_integration_service
        self._launcher_controller = launcher_controller

    @gui_thread_safe
    def _make_force_update_dialog(self, parent: QWidget | None) -> QProgressDialog:
        """Create the force-update progress dialog on the GUI thread.

        The coroutine body may run on a non-GUI loop thread (the dialog
        construction would abort the process there); ``gui_thread_safe``
        marshals the construction synchronously, inline when already on
        the GUI thread as in production (qasync loop).
        """
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QProgressDialog

        dialog = QProgressDialog(
            _("Checking all installed mods..."),
            "",
            0,
            0,
            parent,
        )
        # The force update cannot be cancelled mid-run; hide the
        # cancel affordance instead of leaving a dead button.
        dialog.setCancelButton(None)
        dialog.setWindowTitle(_("Force Update Local Mods"))
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setValue(0)
        return dialog

    @Slot()
    def on_force_update_mods_clicked(self, parent: Any) -> None:
        """Handle the force update mods menu action."""
        try:
            gui_bridge = self._gui_bridge_service

            if self._mod_lock_service.is_operation_in_progress():
                gui_bridge.show_information(
                    _("Operation in Progress"),
                    _(
                        "Another mod operation is currently running. "
                        "Please wait for it to complete."
                    ),
                    parent,
                )
                return

            reply = DialogFactory.question(
                parent,
                self._theme_manager,
                self._preferences_controller,
                _("Force Update Local Mods"),
                _("Check ALL installed mods against Steam Workshop?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

            if not self._mod_lock_service.acquire_operation_lock("force_update"):
                gui_bridge.show_information(
                    _("Operation in Progress"),
                    _("Force update mods operation is already running."),
                    parent,
                )
                return

        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.error("Failed to start force update mods: %s", e)
            self._append_log(
                _("\u274c Failed to start force update mods: {}").format(e)
            )
            return

        try:
            from core.utils.async_helpers import safe_create_task

            force_update_service = self._force_update_service
            if force_update_service is None:
                self._mod_lock_service.release_operation_lock("force_update")
                self._append_log(_("\u274c Force update service is not available."))
                return

            async def run_force_update() -> None:
                """Run force update and handle results.

                Every widget touch (progress dialog, status bar, console
                appends) is marshalled to the GUI thread: the coroutine
                may run on a non-GUI loop thread, where touching widgets
                aborts the process. In production the loop is the qasync
                GUI loop, so marshalling executes inline.
                """

                def _log(message: str) -> None:
                    marshal_to_gui_thread(lambda: self._append_log(message))

                status_bar = self._status_bar_manager
                progress_dialog = None
                try:
                    progress_dialog = self._make_force_update_dialog(
                        parent if isinstance(parent, QWidget) else None
                    )
                    marshal_to_gui_thread(progress_dialog.show)
                    if status_bar is not None:
                        marshal_to_gui_thread(
                            lambda: status_bar.begin_busy(
                                _("Force-updating all mods...")
                            )
                        )
                    _log(_("\U0001f504 Starting force update of all mods..."))
                    (
                        success_count,
                        fail_count,
                    ) = await force_update_service.execute_force_update()

                    if not fail_count:
                        _log(
                            ngettext(
                                "\u2705 Force update completed: {} mod checked",
                                "\u2705 Force update completed: {} mods checked",
                                success_count,
                            ).format(success_count)
                        )
                    else:
                        _log(
                            _(
                                "\u26a0\ufe0f Force update completed: "
                                "{} successful, {} failed"
                            ).format(success_count, fail_count)
                        )
                finally:
                    if progress_dialog is not None:

                        def _close_dialog() -> None:
                            progress_dialog.close()

                        marshal_to_gui_thread(_close_dialog)
                    if status_bar is not None:
                        marshal_to_gui_thread(status_bar.end_busy)
                    cache_manager = self._cache_manager_service
                    if cache_manager is not None:
                        with contextlib.suppress(AttributeError, RuntimeError, OSError):
                            cache_manager.clear_timestamp_cache()
                    self._mod_lock_service.release_operation_lock("force_update")

            task = safe_create_task(run_force_update())
            if task is not None:
                background_tasks.add(task)

                def _consume_task_exception(done_task: Any) -> None:
                    background_tasks.discard(done_task)
                    if not done_task.cancelled() and done_task.exception() is not None:
                        logger.error(
                            "Force update task failed: %s",
                            done_task.exception(),
                        )

                task.add_done_callback(_consume_task_exception)
            if task is None:
                self._mod_lock_service.release_operation_lock("force_update")
                self._append_log(
                    _("\u274c Failed to start force update: no event loop")
                )

        except (KeyError, AttributeError, RuntimeError) as e:
            self._mod_lock_service.release_operation_lock("force_update")
            logger.error("Failed to initiate force update mods: %s", e)
            self._append_log(
                _("\u274c Failed to initiate force update mods: {}").format(e)
            )

    @Slot()
    def on_clean_unused_mods_clicked(self, parent: Any, retry_count: int = 0) -> None:
        """Handle the clean unused mods menu action without blocking the UI.

        The dialog opens immediately in a loading state; installed mods,
        required mods and workshop details are fetched on AsyncRuntime and
        marshalled back through ``CleanupFetchSignals``.
        """
        from gui.main.cleanup_unused_mods_dialog import CleanupUnusedModsDialog

        try:
            if self._mod_lock_service.is_operation_in_progress():
                gui_bridge = self._gui_bridge_service
                gui_bridge.show_information(
                    _("Operation in Progress"),
                    _(
                        "Another mod operation is currently running. "
                        "Please wait for it to complete."
                    ),
                    parent,
                )
                return

            facade = self._mod_management_facade
            mod_business_logic = self._mod_business_logic_service
            metadata_provider = self._mod_metadata_provider

            if mod_business_logic is None or facade is None:
                raise RuntimeError(
                    "mod_business_logic_service and mod_management_facade "
                    "must be provided for cleanup"
                )

            if hasattr(mod_business_logic, "set_required_ids_context"):
                with contextlib.suppress(AttributeError, RuntimeError, TypeError):
                    mod_business_logic.set_required_ids_context(
                        self._application_context
                    )

            mod_business_logic.invalidate_required_mods_cache()

            logger.info(
                "Fetching installed and required mods for cleanup "
                "(required mods may take up to 3 minutes for network lookup)..."
            )
            if self._theme_manager is None:
                raise RuntimeError("theme_manager must be provided for cleanup dialog")

            if not self._mod_lock_service.acquire_operation_lock("clean_unused"):
                gui_bridge = self._gui_bridge_service
                gui_bridge.show_information(
                    _("Operation in Progress"),
                    _("Clean unused mods operation is already running."),
                    parent,
                )
                return

            dialog = CleanupUnusedModsDialog(
                self._theme_manager,
                preferences_controller=self._preferences_controller,
                parent=parent,
            )
            dialog.show_loading(_("Scanning installed mods and favorites..."))
            state = CleanupFetchState(
                handler=self,
                parent=parent,
                retry_count=retry_count,
                facade=facade,
                metadata_provider=metadata_provider,
                dialog=dialog,
                async_runtime=self._async_runtime,
            )
            state.start_fetch()

            result = dialog.exec()
            if result == QDialog.DialogCode.Accepted:
                if self._cache_manager_service:
                    self._cache_manager_service.clear_timestamp_cache()
            else:
                state.cancel()
                if self._mod_lock_service.is_operation_in_progress():
                    self._mod_lock_service.release_operation_lock("clean_unused")
            return

        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.error("Failed to open cleanup dialog: %s", e, exc_info=True)
            self._append_log(_("\u274c Failed to open cleanup dialog: {}").format(e))
            if self._mod_lock_service.is_operation_in_progress():
                self._mod_lock_service.release_operation_lock("clean_unused")
            return

    async def _restart_steam_after_cleanup(self) -> None:
        """Restart the Steam client the app closed for the cleanup."""
        steam_integration = self._steam_integration_service
        if steam_integration is None:
            return
        try:
            restarted = bool(await steam_integration.ensure_steam_running())
        except (OSError, RuntimeError, ValueError) as e:
            logger.warning("Could not restart Steam after cleanup: %s", e)
            return
        if restarted:
            logger.info("Steam restarted after the unused mods cleanup")
        else:
            logger.warning("Steam did not restart, start it manually if needed")

    async def _close_steam_for_cleanup(self) -> bool:
        """Close Steam so the local ACF edit can run.

        Refuses while DayZ is running: DayZ launched through Steam dies with
        its parent process, which would lose the current session.

        Returns:
            True when Steam is confirmed stopped, False otherwise.
        """
        launcher = self._launcher_controller
        if launcher is not None and await asyncio.to_thread(launcher.is_dayz_running):
            logger.warning("Refusing to close Steam: DayZ is running")
            raise RuntimeError("DayZ is running. Quit DayZ before closing Steam.")

        steam_integration = self._steam_integration_service
        if steam_integration is None:
            logger.warning("No Steam integration service, cannot close Steam")
            return False

        logger.info("Closing Steam to complete the unused mods cleanup...")
        stopped = bool(await steam_integration.shutdown_steam_client())
        if stopped:
            logger.info("Steam closed, local cleanup can proceed")
        else:
            logger.warning("Steam did not stop, local cleanup skipped")
        return stopped

    def _finalize_cleanup_fetch(
        self,
        state: CleanupFetchState,
        installed: set[str],
        report: Any,
        mod_details: dict[str, Any],
        steam_running: bool = False,
    ) -> None:
        """Populate the dialog once the background fetch completes (Qt thread)."""
        parent = state.parent_widget
        retry_count = state.retry_count
        dialog = state.dialog
        try:
            required = report.mod_ids
            resolution_info = (
                f" ({report.total_servers - len(report.unresolved_servers)}/{report.total_servers} favorites resolved)"
                if report.total_servers
                else ""
            )
            logger.info(
                f"Clean unused mods: {len(installed)} installed, "
                f"{len(required)} required{resolution_info}"
            )
            if not report.is_complete:
                unresolved = report.unresolved_servers
                logger.warning(
                    f"Cleanup aborted: {len(unresolved)} favorite server(s) could "
                    f"not be resolved: {unresolved}"
                )
                dialog.reject()
                self._mod_lock_service.release_operation_lock("clean_unused")
                if self._cleanup_handle_unresolved_servers(
                    parent, unresolved, retry_count
                ):
                    return
            unused_mod_ids = installed - required
            if installed and required:
                common_mods = installed.intersection(required)
                logger.info(
                    f"Common mods between installed and required: {len(common_mods)}"
                )

            def _release_cleanup_lock() -> None:
                self._mod_lock_service.release_operation_lock("clean_unused")

            if not unused_mod_ids:
                dialog.set_unused_mods(set(), mod_details)
                dialog.set_lock_release_func(_release_cleanup_lock)
                return
            dialog.set_unused_mods(unused_mod_ids, mod_details)
            dialog.set_kept_mods(installed.intersection(required), mod_details)
            if steam_running:
                dialog.show_steam_shutdown_option()

            async def cleanup_task(progress: Callable[[int, int], None]) -> Any:
                if self._status_bar_manager is not None:
                    self._status_bar_manager.begin_busy(_("Cleaning up unused mods..."))
                steam_closed = False
                try:
                    if dialog.steam_shutdown_requested:
                        stopped = await self._close_steam_for_cleanup()
                        if not stopped:
                            return {
                                "error": _(
                                    "Steam could not be closed. Close it "
                                    "manually, then run Clean Unused Mods again."
                                ),
                                "total_cleaned": 0,
                            }
                        steam_closed = True

                    results = await self._mod_management_controller.cleanup_unused_mods(
                        unused_mod_ids=unused_mod_ids,
                        progress_callback=progress,
                    )
                    results["steam_closed_by_app"] = steam_closed
                    if steam_closed and not results.get("error"):
                        await self._restart_steam_after_cleanup()
                    return results
                finally:
                    if self._status_bar_manager is not None:
                        self._status_bar_manager.end_busy()

            dialog.set_cleanup_task(cleanup_task)
            dialog.set_lock_release_func(_release_cleanup_lock)
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.error("Failed to populate cleanup dialog: %s", e, exc_info=True)
            self._append_log(_("\u274c Failed to show cleanup dialog: {}").format(e))
            with contextlib.suppress(AttributeError, RuntimeError, TypeError):
                dialog.reject()
            if self._mod_lock_service.is_operation_in_progress():
                self._mod_lock_service.release_operation_lock("clean_unused")

    def _fail_cleanup_fetch(self, state: CleanupFetchState, message: str) -> None:
        """Show a fetch failure in the dialog (Qt thread) and release the lock."""
        state.dialog.show_fetch_error(message)
        self._append_log(_("\u274c Failed to get unused mods: {}").format(message))
        if self._mod_lock_service.is_operation_in_progress():
            self._mod_lock_service.release_operation_lock("clean_unused")

    def _cleanup_handle_unresolved_servers(
        self, parent: Any, unresolved: set[str], retry_count: int
    ) -> bool:
        """Handle unresolved favorite servers during cleanup.

        Args:
            parent: Parent widget for dialogs.
            unresolved: Set of unresolved server names.
            retry_count: Current retry attempt count.

        Returns:
            True if the cleanup flow should stop, False otherwise.

        """
        gui_bridge = self._gui_bridge_service
        names = "\n".join(f"  • {name}" for name in unresolved)
        retry = gui_bridge.show_confirmation(
            _("Favorite Servers Unreachable"),
            _(
                "Cleanup has been cancelled because the mod list of "
                "{} favorite server(s) could not be "
                "retrieved:\n\n"
                "{}\n\n"
                "These servers are offline, or they did not answer the "
                "mod query. Their mods cannot be distinguished from unused "
                "mods, so no deletion is proposed.\n\n"
                "Close your favorite servers, or make sure they are "
                "online, then try again."
            ).format(len(unresolved), names),
            parent,
        )
        if retry:
            if retry_count < self.MAX_CLEANUP_RETRIES:
                self.on_clean_unused_mods_clicked(parent, retry_count + 1)
            else:
                gui_bridge.show_information(
                    _("Maximum Retries Reached"),
                    _(
                        "You have reached the maximum number of retry "
                        "attempts. Please try again later."
                    ),
                    parent,
                )
        return True
