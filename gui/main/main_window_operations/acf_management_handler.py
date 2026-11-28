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
from collections.abc import Callable, Coroutine
from concurrent.futures import CancelledError, Future
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QObject
from PyQt6.QtCore import pyqtSignal as Signal
from PyQt6.QtCore import pyqtSlot as Slot
from PyQt6.QtWidgets import QMessageBox

from core.i18n import _
from core.interfaces.infrastructure_interfaces import IAsyncRuntime
from core.interfaces.mod_interfaces import IModMetadataProvider
from core.utils.async_helpers import FutureCancelledError, unwrap_future_result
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

if TYPE_CHECKING:
    from core.interfaces.mod_interfaces import IModLockService

logger = get_safe_logger(__name__)


class AcfRemovalState(QObject):  # pyright: ignore[reportUnusedClass]
    """Drive the ACF removal pipeline without blocking the Qt thread.

    Each step submits a coroutine to ``AsyncRuntime`` and chains the next
    step from the ``Future`` done callback. Results are marshalled back to
    the GUI thread through the ``advance``/``failed`` signals (queued
    delivery), so no ``.result()`` ever blocks the UI.
    """

    advance = Signal(str, object)
    failed = Signal(str)

    def __init__(self, handler: AcfManagementHandler, parent: Any, mod_id: str) -> None:
        """Initialize the removal state for one mod ID."""
        super().__init__()
        self._handler = handler
        self.parent_widget = parent
        self.mod_id = mod_id
        self.is_required = False
        self.mod_name = mod_id
        self._pending_is_required = False
        self._finished = False
        self.advance.connect(self._on_advance)
        self.failed.connect(self._on_failed)

    # -- pipeline -----------------------------------------------------

    def start(self) -> None:
        """Submit the first step (required-mod check)."""
        service = self._handler._mod_business_logic_service
        if service is None:
            self._submit_name_step(False)
            return
        self._submit(self._required_factory(service), self._on_required_done)

    def _submit(
        self,
        factory: Callable[[], Coroutine[Any, Any, Any]],
        on_done: Callable[[Future[Any]], None],
    ) -> None:
        """Submit a coroutine factory and chain its completion callback."""
        try:
            future: Future[Any] = self._handler._async_runtime.submit_coroutine(factory)
        except Exception as e:  # pylint: disable=broad-exception-caught
            self._emit_failed(_("AsyncRuntime not available: {}").format(e))
            return
        future.add_done_callback(on_done)

    @staticmethod
    def _unwrap(future: Future[Any]) -> Any:
        """Return the future result, raising on cancellation or error."""
        try:
            return unwrap_future_result(future)
        except FutureCancelledError as e:
            raise RuntimeError("removal step cancelled") from e

    # -- step factories (executed inside the AsyncRuntime loop) --------

    def _required_factory(
        self, service: Any
    ) -> Callable[[], Coroutine[Any, Any, bool]]:
        mod_id = self.mod_id

        async def _run() -> bool:
            return bool(
                await asyncio.wait_for(
                    service.is_mod_required_by_favorites(mod_id), timeout=5
                )
            )

        return _run

    def _name_factory(self, provider: Any) -> Callable[[], Coroutine[Any, Any, str]]:
        mod_id = self.mod_id

        async def _run() -> str:
            name = await asyncio.wait_for(provider.get_mod_name(mod_id), timeout=5)
            return name or mod_id

        return _run

    def _size_factory(self) -> Callable[[], Coroutine[Any, Any, int | None]]:
        handler = self._handler
        mod_id = self.mod_id

        async def _run() -> int | None:
            return await asyncio.to_thread(handler._remove_folder_size, mod_id)

        return _run

    def _steam_check_factory(
        self, steam: Any
    ) -> Callable[[], Coroutine[Any, Any, bool]]:
        async def _run() -> bool:
            return bool(await asyncio.wait_for(steam.is_steam_running(), timeout=10))

        return _run

    def _dayz_check_factory(
        self,
    ) -> Callable[[], Coroutine[Any, Any, bool]]:
        handler = self._handler

        async def _run() -> bool:
            launcher = handler._launcher_controller
            if launcher is None:
                return False
            return bool(await asyncio.to_thread(launcher.is_dayz_running))

        return _run

    def _shutdown_factory(self, steam: Any) -> Callable[[], Coroutine[Any, Any, bool]]:
        async def _run() -> bool:
            try:
                return bool(
                    await asyncio.wait_for(steam.shutdown_steam_client(), timeout=60)
                )
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.error("Could not close Steam: %s", e)
                return False

        return _run

    def _unsubscribe_factory(
        self, client: Any
    ) -> Callable[[], Coroutine[Any, Any, Any]]:
        mod_id = self.mod_id

        async def _run() -> Any:
            try:
                report = await asyncio.wait_for(
                    client.unsubscribe_mods([mod_id]), timeout=30
                )
            except Exception as e:  # pylint: disable=broad-exception-caught
                logger.warning("Could not unsubscribe mod %s from Steam: %s", mod_id, e)
                return None
            if isinstance(report, dict) and report.get("unsubscribed"):
                logger.info("Unsubscribed mod %s from Steam", mod_id)
            else:
                logger.warning(
                    "Mod %s was not unsubscribed from Steam; "
                    "it may be re-downloaded",
                    mod_id,
                )
            return report

        return _run

    def _facade_delete_factory(
        self, facade: Any
    ) -> Callable[[], Coroutine[Any, Any, Any]]:
        mod_id = self.mod_id

        async def _run() -> Any:
            return await asyncio.wait_for(facade.delete_mod_folder(mod_id), timeout=30)

        return _run

    def _direct_factory(
        self,
    ) -> Callable[[], Coroutine[Any, Any, tuple[bool, bool, str | None]]]:
        handler = self._handler
        mod_id = self.mod_id

        async def _run() -> tuple[bool, bool, str | None]:
            acf_manager = handler._acf_manager
            steam = handler._steam_integration_service
            if acf_manager is None or steam is None:
                raise RuntimeError(
                    "acf_manager and steam_integration_service "
                    "must be provided for ACF removal"
                )
            if (
                handler._mod_business_logic_service is None
                or handler._mod_metadata_provider is None
            ):
                raise RuntimeError(
                    "mod_business_logic_service and mod_metadata_provider "
                    "must be provided for ACF removal"
                )
            try:
                library_paths = await asyncio.wait_for(
                    steam.get_steam_library_paths(), timeout=10
                )
                folder_deleted = await asyncio.wait_for(
                    asyncio.to_thread(
                        handler._delete_mod_folders, library_paths, mod_id
                    ),
                    timeout=30,
                )
                remove_ok = await asyncio.wait_for(
                    asyncio.to_thread(
                        acf_manager.remove_mods_from_acf_only,
                        [mod_id],
                        library_paths,
                    ),
                    timeout=30,
                )
                return remove_ok, folder_deleted, None
            except TimeoutError:
                return False, False, _("ACF removal timed out")
            except (OSError, PermissionError, FileNotFoundError) as e:
                return False, False, str(e)

        return _run

    # -- future callbacks (run on the AsyncRuntime thread) ------------

    def _on_required_done(self, future: Future[Any]) -> None:
        """Chain the mod-name fetch after the required check."""
        try:
            is_required = bool(self._unwrap(future))
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Failed to check mod requirement for %s: %s", self.mod_id, e)
            is_required = False
        self._submit_name_step(is_required)

    def _submit_name_step(self, is_required: bool) -> None:
        provider = self._handler._mod_metadata_provider
        if provider is None:
            self.advance.emit("info", (is_required, self.mod_id))
            return
        self._pending_is_required = is_required
        self._submit(self._name_factory(provider), self._on_name_done)

    def _on_name_done(self, future: Future[Any]) -> None:
        """Emit the gathered mod info to the GUI thread."""
        try:
            name = self._unwrap(future) or self.mod_id
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Failed to fetch mod name for %s: %s", self.mod_id, e)
            name = self.mod_id
        self.advance.emit("info", (self._pending_is_required, name))

    def _on_size_done(self, future: Future[Any]) -> None:
        """Emit the measured folder size (None when unavailable)."""
        try:
            size = self._unwrap(future)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.debug("Could not measure mod folder size: %s", e)
            size = None
        self.advance.emit("size", size)

    def _on_steam_check_done(self, future: Future[Any]) -> None:
        """Emit the Steam state; a failed check proceeds like 'not running'."""
        try:
            running = bool(self._unwrap(future))
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Could not check whether Steam is running: %s", e)
            running = False
        self.advance.emit("steam_state", running)

    def _on_dayz_check_done(self, future: Future[Any]) -> None:
        """Emit the DayZ running state; a failed check proceeds as 'not running'."""
        try:
            running = bool(self._unwrap(future))
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning("Could not check whether DayZ is running: %s", e)
            running = False
        self.advance.emit("dayz_state", running)

    def _on_shutdown_done(self, future: Future[Any]) -> None:
        """Emit whether Steam was successfully closed."""
        try:
            stopped = bool(self._unwrap(future))
        except Exception:  # pylint: disable=broad-exception-caught
            stopped = False
        self.advance.emit("steam_shutdown", stopped)

    def _on_unsub_done(self, future: Future[Any]) -> None:
        """Proceed to the deletion step after the Steam unsubscription."""
        try:
            self._unwrap(future)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning(
                "Could not unsubscribe mod %s from Steam: %s", self.mod_id, e
            )
        self.advance.emit("unsubscribed", None)

    def _on_facade_done(self, future: Future[Any]) -> None:
        """Finish on complete facade deletion, else fall back to direct path."""
        try:
            result = self._unwrap(future)
        except Exception as e:  # pylint: disable=broad-exception-caught
            logger.warning(
                "Facade deletion failed for %s, falling back to direct path: %s",
                self.mod_id,
                e,
            )
            self._begin_direct()
            return
        if isinstance(result, tuple) and len(result) == 2 and result[0] and result[1]:
            self.advance.emit("done", (result[0], result[1], None))
            return
        logger.info(
            "Facade deletion incomplete for %s; removing the ACF entry directly",
            self.mod_id,
        )
        self._begin_direct()

    def _on_direct_done(self, future: Future[Any]) -> None:
        """Emit the direct-path removal result to the GUI thread."""
        try:
            payload = self._unwrap(future)
        except Exception as e:  # pylint: disable=broad-exception-caught
            self._emit_failed(str(e))
            return
        self.advance.emit("done", payload)

    # -- GUI-thread steps ----------------------------------------------

    def _on_advance(self, step: str, payload: Any) -> None:
        """Dispatch a completed step (runs on the GUI thread)."""
        if self._finished:
            return
        if step == "info":
            self.is_required, self.mod_name = payload
            if self.is_required:
                self._confirm_and_continue(folder_size=None)
            else:
                self._submit(self._size_factory(), self._on_size_done)
        elif step == "size":
            self._confirm_and_continue(folder_size=payload)
        elif step == "steam_state":
            self._on_steam_state(payload)
        elif step == "dayz_state":
            self._on_dayz_state(payload)
        elif step == "steam_shutdown":
            self._on_shutdown_result(payload)
        elif step == "unsubscribed":
            self._begin_delete()
        elif step == "done":
            self._finish(payload)

    def _confirm_and_continue(self, folder_size: int | None) -> None:
        """Show the confirmation dialog, then check Steam state."""
        if self._handler._remove_confirm(
            self.parent_widget,
            self.mod_id,
            self.mod_name,
            self.is_required,
            folder_size,
        ):
            self._start_steam_check()
        else:
            self._abort()

    def _start_steam_check(self) -> None:
        """Submit the Steam-running check."""
        steam = self._handler._steam_integration_service
        if steam is None:
            self._begin_execute()
            return
        self._submit(self._steam_check_factory(steam), self._on_steam_check_done)

    def _on_steam_state(self, running: bool) -> None:
        """Handle the Steam state once known (GUI thread)."""
        if not running:
            self._begin_execute()
            return
        # Defer the blocking process check to the AsyncRuntime loop.
        self._submit(self._dayz_check_factory(), self._on_dayz_check_done)

    def _on_dayz_state(self, dayz_running: bool) -> None:
        """Continue the Steam-running prompt once the DayZ check resolves."""
        decision = self._handler._steam_running_decision(
            self.parent_widget, dayz_running=dayz_running
        )
        if decision == "shutdown":
            steam = self._handler._steam_integration_service
            self._submit(self._shutdown_factory(steam), self._on_shutdown_done)
        else:
            self._abort()

    def _on_shutdown_result(self, stopped: bool) -> None:
        """Proceed when Steam closed, warn and abort otherwise."""
        if stopped:
            logger.info("Steam closed, proceeding with the ACF entry removal")
            self._begin_execute()
            return
        DialogFactory.warning(
            self.parent_widget,
            self._handler._theme_manager,
            self._handler._preferences_controller,
            _("Steam Still Running"),
            _("Steam could not be closed. Close it manually, then retry."),
        )
        self._abort()

    def _begin_execute(self) -> None:
        """Start the removal: Steam unsubscribe first, then deletion."""
        client = self._handler._remove_get_workshop_client()
        if client is None:
            self._begin_delete()
            return
        self._submit(self._unsubscribe_factory(client), self._on_unsub_done)

    def _begin_delete(self) -> None:
        """Choose the facade or direct deletion path."""
        facade = self._handler._mod_management_facade
        if facade is not None:
            self._submit(self._facade_delete_factory(facade), self._on_facade_done)
        else:
            self._begin_direct()

    def _begin_direct(self) -> None:
        """Submit the direct ACFManager deletion path."""
        self._submit(self._direct_factory(), self._on_direct_done)

    def _finish(self, payload: tuple[bool, bool, str | None]) -> None:
        """Show the removal result and release the lock (GUI thread)."""
        remove_ok, folder_deleted, folder_error = payload
        if folder_error:
            self._handler._append_log(
                _("\u26a0\ufe0f Could not delete mod folder for {}: {}").format(
                    self.mod_id, folder_error
                )
            )
        self._handler._remove_show_result(
            self.parent_widget, self.mod_id, self.mod_name, remove_ok, folder_deleted
        )
        self._release_lock()
        self._finished = True
        self._handler._removal_state = None

    def _abort(self) -> None:
        """Release the lock after a user-declined step."""
        self._release_lock()
        self._finished = True
        self._handler._removal_state = None

    def _release_lock(self) -> None:
        """Release the remove_acf lock when still held."""
        lock = self._handler._mod_lock_service
        if lock.is_operation_in_progress():
            lock.release_operation_lock("remove_acf")

    def _emit_failed(self, message: str) -> None:
        """Marshal a pipeline failure to the GUI thread."""
        self.failed.emit(message)

    def _on_failed(self, message: str) -> None:
        """Show the failure dialog and release the lock (GUI thread)."""
        if self._finished:
            return
        logger.error("Failed to remove ACF entry: %s", message)
        self._handler._append_log(
            _("\u274c Failed to remove ACF entry: {}").format(message)
        )
        DialogFactory.critical(
            self.parent_widget,
            self._handler._theme_manager,
            self._handler._preferences_controller,
            _("Error"),
            _("Failed to remove mod from ACF file: {}").format(message),
        )
        self._release_lock()
        self._finished = True
        self._handler._removal_state = None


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

        try:
            future = self._async_runtime.submit_coroutine(
                steam_integration.get_steam_library_paths()
            )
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
