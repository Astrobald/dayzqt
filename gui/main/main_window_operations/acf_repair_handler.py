"""MainWindow operations handler - automatic ACF repair.

``AcfRepairHandler`` removes ghost mods (installed in the ACF, missing
from disk, and not required by favorite servers, dependencies preserved)
from the ACF files only. Mods still present on disk keep their ACF
entry. The manual ``Remove ACF Entry`` flow is left untouched.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import pyqtSlot as Slot

from core.i18n import _
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory
from gui.common.gui_bridge_service import GUIBridgeService
from gui.main.main_window_operations.acf_repair_state import AcfRepairState

logger = get_safe_logger(__name__)


class AcfRepairHandler:
    """Handles the automatic ACF repair menu action.

    Args:
        mod_lock_service: Service for managing operation locks.
        append_log: Callback to append log messages.
        gui_bridge_service: Service for showing GUI dialogs.
        async_runtime: Runtime used to run coroutines off the GUI thread.
        acf_manager: ACF manager service.
        steam_integration_service: Steam integration service.
        mod_business_logic_service: Service resolving required mods.
        mod_metadata_provider: Service for mod metadata.
        preferences_controller: Optional preferences controller.
        mod_management_facade: Optional mod management facade.
        theme_manager: Optional theme manager for custom dialogs.
        launcher_controller: Optional launcher controller (DayZ state).

    """

    _theme_manager: Any

    def __init__(
        self,
        mod_lock_service: Any,
        append_log: Callable[[str], None],
        gui_bridge_service: GUIBridgeService,
        async_runtime: Any,
        acf_manager: Any = None,
        steam_integration_service: Any = None,
        mod_business_logic_service: Any = None,
        mod_metadata_provider: Any = None,
        preferences_controller: Any = None,
        mod_management_facade: Any = None,
        theme_manager: Any = None,
        launcher_controller: Any = None,
    ) -> None:
        """Initialize the AcfRepairHandler."""
        self._mod_lock_service = mod_lock_service
        self._append_log = append_log
        self._gui_bridge_service = gui_bridge_service
        self._async_runtime = async_runtime
        self._acf_manager = acf_manager
        self._steam_integration_service = steam_integration_service
        self._mod_business_logic_service = mod_business_logic_service
        self._mod_metadata_provider = mod_metadata_provider
        self._preferences_controller = preferences_controller
        self._mod_management_facade = mod_management_facade
        self._theme_manager = theme_manager
        self._launcher_controller = launcher_controller
        self._repair_state: AcfRepairState | None = None

    @Slot()
    def on_repair_acf_clicked(self, parent: Any) -> None:
        """Handle the Repair ACF File menu action."""
        try:
            if not self._ensure_lock(parent):
                return
            self._repair_state = AcfRepairState(
                parent=parent,
                acf_manager=self._acf_manager,
                mod_business_logic_service=self._mod_business_logic_service,
                steam_integration_service=self._steam_integration_service,
                launcher_controller=self._launcher_controller,
                async_runtime=self._async_runtime,
                mod_lock_service=self._mod_lock_service,
                append_log=self._append_log,
                theme_manager=self._theme_manager,
                preferences_controller=self._preferences_controller,
                get_workshop_client=self._get_workshop_client,
                on_finished=self._on_repair_state_finished,
            )
            self._repair_state.start()

        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.error("Failed to repair ACF file: %s", e)
            self._append_log(_("Failed to repair ACF file: {}").format(e))
            DialogFactory.critical(
                parent,
                self._theme_manager,
                self._preferences_controller,
                _("Error"),
                _("Failed to repair the ACF file: {}").format(e),
            )
            if self._mod_lock_service.is_operation_in_progress():
                self._mod_lock_service.release_operation_lock("repair_acf")

    def _ensure_lock(self, parent: Any) -> bool:
        """Ensure the repair operation lock is acquired.

        Args:
            parent: Parent widget for dialogs.

        Returns:
            True if the lock was acquired, False otherwise.

        """
        if self._mod_lock_service.is_operation_in_progress():
            self._show_busy(parent)
            return False
        if not self._mod_lock_service.acquire_operation_lock("repair_acf"):
            self._show_busy(parent)
            return False
        return True

    def _show_busy(self, parent: Any) -> None:
        """Show the "operation in progress" notice."""
        gui_bridge = self._gui_bridge_service
        if gui_bridge:
            gui_bridge.show_information(
                _("Operation in Progress"),
                _(
                    "Another mod operation is currently running. "
                    "Please wait for it to complete."
                ),
                parent,
            )

    def _get_workshop_client(self) -> Any:
        """Resolve the workshop API client from the mod management facade."""
        facade = self._mod_management_facade
        if facade is None:
            return None
        getter = getattr(facade, "get_workshop_api_client", None)
        if getter is not None:
            return getter()
        return getattr(facade, "_workshop_api_client", None)

    def _on_repair_state_finished(self) -> None:
        """Callback invoked by the repair state when the pipeline ends.

        Clears the handler's reference to the state so the lock can be
        re-acquired on the next repair attempt.
        """
        self._repair_state = None


__all__ = ["AcfRepairHandler"]
