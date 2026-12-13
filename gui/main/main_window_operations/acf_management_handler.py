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

import contextlib
from collections.abc import Callable
from concurrent.futures import CancelledError
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import QMessageBox

from core.i18n import _
from core.interfaces.infrastructure_interfaces import IAsyncRuntime
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.utils.mod_id_rules import (
    MAX_MOD_ID_DIGITS,
    MIN_MOD_ID_DIGITS,
    is_valid_mod_id_format,
)
from core.utils.safe_logging import get_safe_logger
from gui.common.dialog_factory import DialogFactory
from gui.common.gui_bridge_service import GUIBridgeService
from gui.common.mod_info_manager import ModInfoManager
from gui.common.text_input_dialog import TextInputDialog
from gui.main.main_window_operations.acf_removal_state import AcfRemovalState

if TYPE_CHECKING:
    from core.interfaces.mod_interfaces import IModLockService

logger = get_safe_logger(__name__)


class AcfManagementHandler:
    """Handles ACF file management operations.

    Manages manual mod removal from ACF files with validation.

    Args:
        mod_lock_service: Service for managing operation locks.
        append_log: Callback to append log messages.
        gui_bridge_service: Service for showing GUI dialogs.
        acf_manager: ACF manager service.
        steam_integration_service: Steam integration service.
        mod_business_logic_service: Service for mod business logic.
        mod_metadata_provider: Service for mod metadata.
        preferences_controller: Optional preferences controller for app_id resolution.
        mod_management_facade: Optional mod management facade for deletion.
        theme_manager: Optional theme manager for custom dialogs.

    """

    _theme_manager: Any

    def __init__(
        self,
        mod_lock_service: IModLockService,
        append_log: Callable[[str], None],
        gui_bridge_service: GUIBridgeService,
        async_runtime: IAsyncRuntime,
        acf_manager: Any = None,
        steam_integration_service: Any = None,
        mod_business_logic_service: Any = None,
        mod_metadata_provider: IModMetadataProvider | None = None,
        preferences_controller: Any = None,
        mod_management_facade: Any = None,
        theme_manager: Any = None,
        launcher_controller: Any = None,
    ) -> None:
        """Initialize the AcfManagementHandler."""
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
        self._removal_state: AcfRemovalState | None = None

    @Slot()
    def on_remove_acf_entry_clicked(self, parent: Any) -> None:
        """Handle the remove ACF entry menu action - opens dialog for manual mod removal."""
        try:
            mod_id = self._remove_prompt_mod_id(parent)
            if mod_id is None:
                return

            if not self._remove_ensure_lock(parent):
                return

            self._removal_state = AcfRemovalState(self, parent, mod_id)
            self._removal_state.start()

        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:  # pylint: disable=broad-exception-caught
            logger.error("Failed to remove ACF entry: %s", e)
            self._append_log(_("\u274c Failed to remove ACF entry: {}").format(e))
            DialogFactory.critical(
                parent,
                self._theme_manager,
                self._preferences_controller,
                _("Error"),
                _("Failed to remove mod from ACF file: {}").format(e),
            )
            if self._mod_lock_service.is_operation_in_progress():
                self._mod_lock_service.release_operation_lock("remove_acf")

    def _remove_prompt_mod_id(self, parent: Any) -> str | None:
        """Prompt the user for a mod ID to remove.

        Args:
            parent: Parent widget for the dialog.

        Returns:
            The entered mod ID, or None if the user cancelled.

        """
        mod_id, ok = TextInputDialog.get_text_value(
            theme_manager=self._theme_manager,
            title=_("Remove ACF Entry"),
            label=_("Enter the mod ID to remove from ACF file:"),
            parent=parent,
            preferences_controller=self._preferences_controller,
            placeholder_text=_("e.g. 1234567890"),
        )
        if not ok or not mod_id.strip():
            return None

        mod_id = mod_id.strip()
        if not is_valid_mod_id_format(mod_id):
            DialogFactory.warning(
                parent,
                self._theme_manager,
                self._preferences_controller,
                _("Invalid Mod ID"),
                _("'{}' is not a valid mod ID. Enter {}-{} digits.").format(
                    mod_id, MIN_MOD_ID_DIGITS, MAX_MOD_ID_DIGITS
                ),
            )
            return None

        return mod_id

    def _remove_ensure_lock(self, parent: Any) -> bool:
        """Ensure the remove operation lock is acquired.

        Args:
            parent: Parent widget for dialogs.

        Returns:
            True if the lock was acquired, False otherwise.

        """
        if self._mod_lock_service.is_operation_in_progress():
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
            return False
        if not self._mod_lock_service.acquire_operation_lock("remove_acf"):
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
            return False
        return True

    def _workshop_folder(self, library_path: Any, mod_id: str) -> Any:
        """Build the workshop folder of a mod for a given library.

        Args:
            library_path: Steam library root.
            mod_id: The mod ID.

        Returns:
            Path of the mod folder inside that library.

        """
        acf_manager = self._acf_manager
        app_id = acf_manager.app_id if acf_manager is not None else None
        return library_path / "steamapps" / "workshop" / "content" / app_id / mod_id

    def _is_inside_workshop(self, mod_path: Any, mod_id: str) -> bool:
        """Check that a mod folder stays inside the workshop content directory.

        A mod ID built from user input is used to build the path, so it must
        not escape the workshop directory (absolute path, ``..``, or a
        non-numeric value).

        Args:
            mod_path: Folder path built for the mod ID.
            mod_id: The mod ID the path was built from.

        Returns:
            True when the resolved path is inside the workshop content
            directory, False otherwise.
        """
        if not is_valid_mod_id_format(mod_id):
            logger.warning("Refusing unsafe mod ID for folder deletion: %r", mod_id)
            return False
        try:
            content_dir = mod_path.parent.resolve()
            resolved = mod_path.resolve()
        except (OSError, RuntimeError, ValueError) as e:
            logger.warning("Could not resolve mod path %s: %s", mod_path, e)
            return False
        if resolved == content_dir or content_dir not in resolved.parents:
            logger.warning(
                "Blocked deletion of %s: outside the workshop content directory",
                resolved,
            )
            return False
        return True

    def _remove_folder_size(self, mod_id: str) -> int | None:
        """Return the size of the mod folder that removal would delete.

        The confirmation dialog states how much disk space is about to be
        freed, so the user can weigh the deletion before confirming.

        Args:
            mod_id: The mod ID whose folder is measured.

        Returns:
            Size in bytes, or None when the folder cannot be located.

        """
        acf_manager = self._acf_manager
        steam_integration = self._steam_integration_service
        if acf_manager is None or steam_integration is None:
            return None

        paths_result: Any = None
        try:
            paths_result = steam_integration.get_steam_library_paths()
            future = self._async_runtime.submit_coroutine(paths_result)
        except (
            RuntimeError,
            AttributeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
        ) as e:
            # Submission refused before scheduling: when the result is a
            # coroutine it was never started, so close it instead of
            # leaking it until garbage collection.
            close = getattr(paths_result, "close", None)
            if callable(close):
                close()
            logger.debug("Could not resolve library paths for size: %s", e)
            return None
        try:
            library_paths = future.result(timeout=5)
        except (
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            TimeoutError,
            CancelledError,
        ) as e:
            logger.debug("Could not resolve library paths for size: %s", e)
            return None

        try:
            for library_path in library_paths:
                mod_folder = self._workshop_folder(library_path, mod_id)
                if mod_folder.is_dir():
                    total = 0
                    for entry in mod_folder.rglob("*"):
                        with contextlib.suppress(OSError):
                            if entry.is_file():
                                total += entry.stat().st_size
                    return total
        except (OSError, TypeError, AttributeError) as e:
            logger.debug("Could not measure mod folder size: %s", e)
        return None

    def _remove_confirm(
        self,
        parent: Any,
        mod_id: str,
        mod_name: str,
        is_required: bool,
        folder_size: int | None = None,
    ) -> bool:
        """Ask the user to confirm mod removal.

        Args:
            parent: Parent widget for the dialog.
            mod_id: The mod ID to remove.
            mod_name: Display name of the mod.
            is_required: Whether the mod is required by favorite servers.
            folder_size: Size in bytes of the folder to delete, or None
                when it could not be measured.

        Returns:
            True if the user confirms, False otherwise.

        """
        if is_required:
            reply = DialogFactory.question(
                parent,
                self._theme_manager,
                self._preferences_controller,
                _("Warning: Mod Required"),
                _(
                    "\u26a0\ufe0f Mod '{}' (ID: {}) is REQUIRED by your "
                    "favorite servers!\n\n"
                    "Removing it will prevent joining those servers.\n\n"
                    "{}"
                ).format(mod_name, mod_id, self._remove_deletion_notice()),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
        else:
            size_text = (
                "\n\n"
                + _("This will permanently delete {} of files from disk.").format(
                    ModInfoManager.format_size(folder_size)
                )
                if folder_size
                else ""
            )
            reply = DialogFactory.question(
                parent,
                self._theme_manager,
                self._preferences_controller,
                _("Confirm Removal"),
                _("Remove mod '{}' (ID: {}) from the ACF file?").format(
                    mod_name, mod_id
                )
                + f"\n\n{self._remove_deletion_notice()}{size_text}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
        return reply == QMessageBox.StandardButton.Yes

    def _remove_deletion_notice(self) -> str:
        """Return the warning shown before a mod is removed from the ACF.

        Only the ACF registry entry is removed: the mod files themselves are
        deleted without any backup, which is safe because Steam Workshop
        always serves the latest version.

        Returns:
            The multi-line warning text.
        """
        return _(
            "The mod folder and all its files are deleted from disk. "
            "No backup of the mod is kept: it is always re-downloadable "
            "from Steam Workshop.\n"
            "Only the ACF entry is removed (the ACF file itself is backed "
            "up before it is edited)."
        )

    def _remove_get_workshop_client(self) -> Any:
        """Resolve the workshop API client from the mod management facade."""
        facade = self._mod_management_facade
        if facade is None:
            return None
        getter = getattr(facade, "get_workshop_api_client", None)
        if getter is not None:
            return getter()
        return getattr(facade, "_workshop_api_client", None)

    def _steam_running_decision(
        self, parent: Any, dayz_running: bool | None = None
    ) -> str:
        """Handle the Steam-running prompt before an ACF removal.

        Steam rewrites the ACF files from memory on exit, so an edit made
        while it runs is silently discarded.

        Args:
            parent: Parent widget for dialogs.
            dayz_running: Precomputed DayZ process state. When None, the
                check runs synchronously (kept for direct callers/tests).

        Returns:
            ``"shutdown"`` when the user agreed to close Steam,
            ``"abort"`` when the removal must stop.
        """
        launcher = self._launcher_controller
        if dayz_running is None:
            dayz_running = launcher is not None and launcher.is_dayz_running()
        if dayz_running:
            DialogFactory.warning(
                parent,
                self._theme_manager,
                self._preferences_controller,
                _("DayZ Is Running"),
                _("DayZ is running. Quit DayZ before removing a mod entry."),
            )
            return "abort"

        reply = DialogFactory.question(
            parent,
            self._theme_manager,
            self._preferences_controller,
            _("Steam Is Running"),
            _(
                "Steam is running. It will overwrite the ACF change on exit.\n\n"
                "Close Steam now to complete the removal?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return "abort"

        logger.info("Closing Steam to complete the ACF entry removal...")
        return "shutdown"

    def _delete_mod_folders(self, library_paths: Any, mod_id: str) -> bool:
        """Delete the mod folder from the first library containing it.

        Args:
            library_paths: Steam library roots to scan.
            mod_id: The mod ID whose folder is deleted.

        Returns:
            True when a folder was deleted, False otherwise.

        """
        acf_manager = self._acf_manager
        if acf_manager is None:
            return False
        folder_deleted = False
        for library_path in library_paths:
            mod_folder = self._workshop_folder(library_path, mod_id)
            if not self._is_inside_workshop(mod_folder, mod_id):
                continue
            if mod_folder.exists() and acf_manager.delete_mod_folder_with_retry(
                mod_folder, mod_id
            ):
                folder_deleted = True
                break
        return folder_deleted

    def _remove_show_result(
        self,
        parent: Any,
        mod_id: str,
        mod_name: str,
        remove_ok: bool,
        folder_deleted: bool,
    ) -> None:
        """Show the result of the removal operation.

        Args:
            parent: Parent widget for dialogs.
            mod_id: The removed mod ID.
            mod_name: Display name of the removed mod.
            remove_ok: Whether ACF removal succeeded.
            folder_deleted: Whether the mod folder was deleted.

        """
        if remove_ok:
            self._append_log(_("\u2705 Removed mod {} from ACF file").format(mod_id))
        else:
            self._append_log(
                _("\u26a0\ufe0f ACF update may have failed for mod {} (ID: {})").format(
                    mod_name, mod_id
                )
            )
        if folder_deleted:
            self._append_log(_("\U0001f5d1\ufe0f Deleted mod folder {}").format(mod_id))
        else:
            self._append_log(
                _("[i] Mod folder not found for {} (or already deleted)").format(mod_id)
            )

        if remove_ok:
            if folder_deleted:
                DialogFactory.information(
                    parent,
                    self._theme_manager,
                    self._preferences_controller,
                    _("Mod Removed"),
                    _(
                        "Mod '{}' (ID: {}) has been removed from ACF and "
                        "deleted from disk."
                    ).format(mod_name, mod_id),
                )
            else:
                DialogFactory.information(
                    parent,
                    self._theme_manager,
                    self._preferences_controller,
                    _("Mod Removed"),
                    _(
                        "Mod '{}' (ID: {}) has been removed from ACF file.\n"
                        "The mod folder was not found on disk."
                    ).format(mod_name, mod_id),
                )
        else:
            DialogFactory.warning(
                parent,
                self._theme_manager,
                self._preferences_controller,
                _("Warning"),
                _(
                    "Mod '{}' (ID: {}) was removed from display but "
                    "ACF update may have failed."
                ).format(mod_name, mod_id),
            )


__all__ = ["AcfManagementHandler", "AcfRemovalState"]
