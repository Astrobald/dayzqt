"""Selected server components: display, refresh, distance, mod query, launch, favorites, preferences."""

from __future__ import annotations

import contextlib
import traceback
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from gui.server_browser.server_mods_list_widget.main import ServerModsListWidget


from PyQt6.QtWidgets import QApplication, QInputDialog, QLineEdit

from core.controllers.launcher_controller import ILauncherController
from core.i18n import _
from core.interfaces.infrastructure_interfaces import (
    IPreferencesController,
)
from core.interfaces.steam_interfaces import ISteamIntegrationService
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.safe_logging import get_safe_logger, sanitize_error_message
from gui.common.dialog_factory import DialogFactory  # pylint: disable=ungrouped-imports
from gui.common.launch_coordinator import (
    LaunchCoordinator,
)
from gui.common.launch_progress_panel import LaunchProgressPanel

from ..server_flags import is_server_passworded

# Create a module-level logger
logger = get_safe_logger(__name__)


class ILaunchManager(ABC):
    """Interface for managing game launching."""

    @abstractmethod
    async def launch_steam(self) -> None:
        """Launch Steam client."""

    @abstractmethod
    def set_progress_view(self, progress_view: LaunchProgressPanel) -> None:
        """Inject the embedded launch progress view."""

    @abstractmethod
    def set_server_mods_widget(self, server_mods_widget: ServerModsListWidget) -> None:
        """Inject the server mods widget for progress updates."""

    @abstractmethod
    def launch_dayz_preparation(
        self, server_data: dict[str, Any] | None, force_check: bool
    ) -> bool:
        """Prepare DayZ launch (validation only, no game launch)."""

    @abstractmethod
    def execute_final_connect(self, server_data: dict[str, Any] | None = None) -> None:
        """Execute the final game launch on the current coordinator."""

    def fail_preparation(self, message: str) -> None:
        """Report a preparation failure to the progress view.

        Emitting through the progress view produces the terminal
        ``launch_error`` signal the mods panel waits for; without it the
        panel would stay in PREPARING forever.
        """
        progress_view = getattr(self, "_progress_view", None)
        if progress_view is not None:
            progress_view.show_error(message)

    @abstractmethod
    def cancel_current_preparation(self) -> None:
        """Cancel the launch preparation in progress, if any."""

    @abstractmethod
    def request_cancel_after_current_download(self) -> None:
        """Stop the preparation once the current mod download finishes."""

    @abstractmethod
    def _on_coordinator_mod_progress(self, progress: ModProgress) -> None:
        """Handle mod progress updates from the launch coordinator."""


class LaunchManager(ILaunchManager):
    """Manages launching Steam and DayZ."""

    def __init__(
        self,
        steam_integration_service: ISteamIntegrationService,
        launcher_controller: ILauncherController,
        preferences_controller: IPreferencesController,
    ):
        """Initialize the LaunchManager."""
        self.steam_integration_service = steam_integration_service
        self.launcher_controller = launcher_controller
        self.preferences_controller = preferences_controller
        self._progress_view: LaunchProgressPanel | None = None
        self._current_coordinator: LaunchCoordinator | None = None
        self._server_mods_widget: ServerModsListWidget | None = None

    def set_progress_view(self, progress_view: LaunchProgressPanel) -> None:
        """Inject the embedded launch progress view."""
        self._progress_view = progress_view

    def set_server_mods_widget(self, server_mods_widget: ServerModsListWidget) -> None:
        """Inject the server mods widget for progress updates."""
        self._server_mods_widget = server_mods_widget

    async def launch_steam(self) -> None:
        """Launch Steam client."""
        try:
            await self.steam_integration_service.launch_steam()
        except (AttributeError, RuntimeError, OSError, ValueError) as e:
            logger.error("Failed to launch Steam: %s", e)
            DialogFactory.critical(
                None,
                None,
                self.preferences_controller,
                _("Launch Failed"),
                _("Failed to launch Steam: {}").format(sanitize_error_message(str(e))),
            )

    def launch_dayz_preparation(
        self, server_data: dict[str, Any] | None, force_check: bool
    ) -> bool:
        """Prepare DayZ launch (validation only, no game launch)."""
        if not server_data:
            DialogFactory.warning(
                None,
                None,
                self.preferences_controller,
                _("No Server"),
                _("Please select a server."),
            )
            self.fail_preparation(_("No Server"))
            return False

        if is_server_passworded(server_data) and not server_data.get("server_password"):
            password = self._prompt_server_password(server_data)
            if password is None:
                self.fail_preparation(_("Launch stopped by user."))
                return False
            server_data["server_password"] = password

        if self._progress_view is None:
            logger.error("LaunchManager: progress view not set, cannot prepare launch")
            return False

        try:
            # Cancel any preparation still in progress. Disconnect the old
            # coordinator first so a late terminal emission from its queued
            # worker cannot reach the shared progress view during the new
            # preparation (stale stopped/failure flicker).
            if self._current_coordinator:
                self._current_coordinator.disconnect_internal_signals()
                with contextlib.suppress(TypeError, RuntimeError):
                    self._current_coordinator.signals.mod_progress_updated.disconnect(
                        self._on_coordinator_mod_progress
                    )
                self._current_coordinator.cancel()

            # Create the launch coordinator with the embedded progress view;
            # all launch operations go through the launcher controller.
            new_coordinator = LaunchCoordinator(
                launcher_controller=self.launcher_controller,
                progress_view=self._progress_view,
            )

            # Store reference to current coordinator
            self._current_coordinator = new_coordinator

            # Connect mod progress signal to our handler
            new_coordinator.signals.mod_progress_updated.connect(
                self._on_coordinator_mod_progress
            )

            # Start preparation only (no game launch)
            # Pass force_check to the launch process
            new_coordinator.prepare_launch(
                server_data, force_mod_validation=force_check
            )

            return True

        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.error(
                "Failed to start launch preparation: %s\n%s",
                e,
                traceback.format_exc(),
            )
            DialogFactory.critical(
                None,
                None,
                self.preferences_controller,
                _("Preparation Failed"),
                _("Failed to start preparation: {}").format(
                    sanitize_error_message(str(e))
                ),
            )
            self.fail_preparation(_("Preparation Failed"))
            return False

    @staticmethod
    def _prompt_server_password(server_data: dict[str, Any]) -> str | None:
        """Ask for the server password; return None when the user cancels."""
        server_name = server_data.get("name", _("this server"))
        text, ok = QInputDialog.getText(
            QApplication.activeWindow(),
            _("Server Password"),
            _("'{}' requires a password:").format(server_name),
            QLineEdit.EchoMode.Password,
        )
        if not ok or not text:
            return None
        return text

    def execute_final_connect(self, server_data: dict[str, Any] | None = None) -> None:
        """Execute the final game launch on the current coordinator."""
        if self._current_coordinator is None:
            logger.warning("LaunchManager: no coordinator, cannot connect to server")
            return
        self._current_coordinator.execute_final_launch(server_data)

    def cancel_current_preparation(self) -> None:
        """Cancel the current launch preparation, if any."""
        if self._current_coordinator:
            self._current_coordinator.cancel()

    def request_cancel_after_current_download(self) -> None:
        """Stop the preparation once the current mod download finishes."""
        if self._current_coordinator:
            self._current_coordinator.request_soft_cancel()

    def _on_coordinator_mod_progress(self, progress: ModProgress) -> None:
        """Handle mod progress updates from the launch coordinator."""
        logger.info(
            "LaunchManager: Mod progress update - %s - %s - %s%% - %s/%s",
            progress.mod_id,
            progress.status,
            progress.percent,
            progress.downloaded,
            progress.total,
        )
        if self._server_mods_widget:
            handlers = self._server_mods_widget._progress_handlers
            if progress.percent >= 100 and progress.phase == ModDownloadPhase.COMPLETED:
                # Mark the mod as installed so its status cell refreshes
                logger.info(
                    f"LaunchManager: Restoring status for mod {progress.mod_id}"
                )
                handlers.mark_mod_installed(progress.mod_id)
            elif progress.percent < 0:
                # Error state - always propagate to the cell, even if the
                # progress widget was already set up (otherwise the cell
                # stays frozen on its last value).
                handlers.setup_mod_progress(progress.mod_id)
                handlers.update_mod_progress(
                    progress.mod_id,
                    -1,
                    progress.display_text,
                    progress.downloaded,
                    progress.total,
                )
            elif progress.phase == ModDownloadPhase.PENDING and not progress.percent:
                # Setup progress widget when download starts (idempotent)
                if handlers.setup_mod_progress(progress.mod_id):
                    logger.info(
                        f"LaunchManager: Progress widget set up for mod {progress.mod_id}"
                    )
            else:
                # Update progress with size information; the phase decides
                # which status text the cell displays.
                handlers.setup_mod_progress(progress.mod_id)
                handlers.update_mod_progress(
                    progress.mod_id,
                    progress.percent,
                    progress.display_text,
                    progress.downloaded,
                    progress.total,
                )
