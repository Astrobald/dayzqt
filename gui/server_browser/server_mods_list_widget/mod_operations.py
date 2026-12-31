"""Mod operation workflows for ServerModsListWidget.

This module owns install/update, delete, repair and Workshop-open flows,
keeping the main widget focused on UI orchestration.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QThreadPool, QTimer
from PyQt6.QtWidgets import QMessageBox

from core.i18n import _, ngettext
from core.types.mod_operation_result import ModOperationResult
from core.types.mod_progress import ModDownloadPhase, ModProgress
from core.utils.async_helpers import safe_create_task
from core.utils.cancellation import CancellationToken
from core.utils.safe_logging import get_safe_logger
from gui.common.background_tasks import background_tasks
from gui.common.background_worker import Worker
from gui.common.gui_thread_safe import single_shot
from gui.server_browser.server_mods_list_widget.helpers import (
    format_time_updated,
)

if TYPE_CHECKING:
    from core.interfaces.mod_interfaces import IModLockService
    from gui.server_browser.server_mods_list_widget.main import ServerModsListWidget

logger = get_safe_logger(__name__)


OPERATION_LOCK_INSTALL = "install"
OPERATION_LOCK_DELETE = "delete"
OPERATION_LOCK_REPAIR = "repair"


class ModOperations:
    """Install, update, delete and repair mod operations."""

    def __init__(self, parent: ServerModsListWidget) -> None:
        """Initialize the ModOperations."""
        self.parent = parent
        self._pending_progress_timers: dict[str, QTimer] = {}

    def _lock_service(self) -> IModLockService | None:
        """Return the widget's mod lock service, if any."""
        return self.parent._mod_lock_service

    def _try_acquire_lock(self, op_type: str) -> bool:
        """Try to acquire the per-operation lock.

        Returns True if the lock was acquired (or no lock service is
        configured — fail-open to keep tests and back-compat working).
        """
        lock = self._lock_service()
        if lock is None:
            return True
        if lock.acquire_operation_lock(op_type):
            return True
        logger.debug("Mod operation %s denied: already in progress", op_type)
        return False

    def _release_lock(self, op_type: str) -> None:
        """Release the operation lock for the given operation type."""
        lock = self._lock_service()
        if lock is None:
            return
        lock.release_operation_lock(op_type)

    def cancel_pending_progress_timers(self) -> None:
        """Cancel any pending progress widget setup timers."""
        for mod_id, timer in list(self._pending_progress_timers.items()):
            timer.stop()
            del self._pending_progress_timers[mod_id]

    def handle_install_update(self, mod_id: str) -> None:
        """Handle install/update button click for a single mod."""
        parent = self.parent
        if parent.on_install_update_mod:
            parent.on_install_update_mod(mod_id)
            single_shot(1000, parent._refresh_mod_list_after_operation)
            return

        if not self._try_acquire_lock(OPERATION_LOCK_INSTALL):
            parent._show_message_box(
                QMessageBox.Icon.Information,
                _("Operation in Progress"),
                _("An install/update operation is already running for this widget."),
            )
            parent.mods_status_changed.emit()
            return

        self._cancellation_token = CancellationToken()
        parent.set_current_cancellation_token(self._cancellation_token)
        self.setup_install_progress(mod_id)
        self._supervised_task(
            parent._async_install_update_mod(mod_id, self._cancellation_token),
            OPERATION_LOCK_INSTALL,
            cancellation_token=self._cancellation_token,
        )

    async def async_install_update(
        self, mod_id: str, cancellation_token: CancellationToken | None = None
    ) -> None:
        """Install or update a single mod asynchronously."""
        parent = self.parent
        mod_controller = parent._mod_controller
        if mod_controller is None:
            logger.error("Mod management controller not available for mod %s", mod_id)
            parent._on_worker_error(_("Mod management controller is not available."))
            parent._progress_handlers._finish_operation_ui()
            self._release_lock(OPERATION_LOCK_INSTALL)
            return

        try:
            result: ModOperationResult = await mod_controller.update_server_mods(
                [mod_id],
                progress_callback=self._create_mod_progress_callback([mod_id]),
                cancellation_token=cancellation_token,
            )
        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.error(f"[DIAGNOSTIC] Exception in update_server_mods: {e}")
            parent._on_worker_error(str(e))
            parent._progress_handlers._finish_operation_ui()
            self._release_lock(OPERATION_LOCK_INSTALL)
            return

        try:
            await parent._async_on_controller_update_finished(
                result, requested_mod_ids=[mod_id]
            )
        finally:
            self._release_lock(OPERATION_LOCK_INSTALL)

    def _supervised_task(
        self,
        coro: Coroutine[Any, Any, Any],
        lock_name: str,
        cancellation_token: CancellationToken | None = None,
    ) -> None:
        """Create a supervised asyncio task for a mod operation.

        The task is monitored for unhandled exceptions. If task creation
        fails or the task ends in error, the UI is notified and the lock
        is released so the widget does not stay permanently disabled.

        ``cancellation_token`` identifies the operation owning the shared
        cancel slot: the slot is cleared only when this task's token is
        still the current one, so a finishing operation cannot break the
        cancel button of a concurrent one.
        """
        parent = self.parent
        task = safe_create_task(coro)
        if task is None:
            logger.error("Failed to create task for mod operation '%s'", lock_name)
            parent._on_worker_error(_("Failed to start operation (no event loop)"))
            self._release_lock(lock_name)
            if (
                cancellation_token is not None
                and parent._current_cancellation_token is cancellation_token
            ):
                parent.set_current_cancellation_token(None)
            return

        background_tasks.add(task)
        task.add_done_callback(background_tasks.discard)
        task.add_done_callback(
            lambda finished: self._handle_task_exception(finished, parent, lock_name)
        )

        def _reset_cancel_button(finished: asyncio.Task[Any]) -> None:
            if cancellation_token is None:
                return
            if parent._current_cancellation_token is not cancellation_token:
                return
            parent.set_current_cancellation_token(None)

        task.add_done_callback(_reset_cancel_button)

    def _handle_task_exception(
        self, task: asyncio.Task[Any], parent: Any, lock_name: str
    ) -> None:
        """Report unhandled exceptions from a supervised mod task."""
        if task.cancelled():
            # Task.exception() raises CancelledError (a BaseException) on
            # cancelled tasks; release the operation lock either way.
            self._release_lock(lock_name)
            return
        try:
            exc = task.exception()
        except asyncio.InvalidStateError:
            return
        if exc is None:
            return

        if isinstance(exc, RuntimeError):
            exc_str = str(exc)
            if "wrapped C/C++ object" in exc_str and "has been deleted" in exc_str:
                logger.debug(
                    "Exception ignored: widget already cleaned up for %s: %s",
                    lock_name,
                    exc_str,
                )
                self._release_lock(lock_name)
                return

        logger.error(
            "Unhandled exception in mod operation '%s': %s",
            lock_name,
            exc,
            exc_info=True,
        )
        parent._on_worker_error(str(exc))
        self._release_lock(lock_name)

    def _create_mod_progress_callback(
        self, mod_ids: list[str]
    ) -> Callable[[ModProgress], None]:
        """Create a progress callback for all mods in a batch.

        Args:
            mod_ids: List of mod IDs in the batch

        Returns:
            A progress callback function that updates the UI for each mod
        """
        parent = self.parent
        tracked_ids = set(mod_ids)

        def progress_callback(progress: ModProgress) -> None:
            """Progress callback for mod operations."""
            try:
                mod_id = progress.mod_id
                if mod_id in tracked_ids:
                    # Ensure the per-mod cell exists even if the 500 ms setup
                    # timer has not fired yet (short downloads). Idempotent.
                    parent._progress_handlers.setup_mod_progress(mod_id)
                    parent._progress_handlers.update_mod_progress(
                        mod_id,
                        progress.percent,
                        progress.display_text,
                        progress.downloaded,
                        progress.total,
                    )
                    # Update the status column as soon as a mod completes, so
                    # the user sees the result without waiting for the whole
                    # batch.  Mirrors the Launch path (selected_server_components).
                    if (
                        progress.percent >= 100
                        and progress.phase == ModDownloadPhase.COMPLETED
                    ):
                        parent._progress_handlers.mark_mod_installed(mod_id)
            except RuntimeError as e:
                if "wrapped C/C++ object" in str(e):
                    logger.debug(
                        "Progress callback skipped: widget already deleted for mod %s",
                        progress.mod_id,
                    )
                else:
                    raise

        return progress_callback

    def setup_install_progress(self, mod_id: str) -> None:
        """Set up progress UI before starting the install/update."""
        parent = self.parent
        parent.installed_mods_tracker.reset()

        # Setup the main progress bar for overall progress
        parent.progress_manager.setup_download_progress(
            progress_bar=parent.progress_bar,
            button=None,
            initial_message=_("Preparing to install/update mod {}...").format(mod_id),
        )
        parent.progress_bar.setVisible(True)
        parent.progress_bar.setRange(0, 100)
        parent.progress_bar.setValue(0)
        parent.progress_bar.raise_()

        # Show the per-mod progress cell immediately; the callback also
        # ensures the cell exists, so short downloads are not missed.
        timer = QTimer(parent)
        timer.setSingleShot(True)
        try:
            timer.timeout.connect(
                lambda: parent._progress_handlers.setup_mod_progress(mod_id)
            )
            timer.start(0)
            self._pending_progress_timers[mod_id] = timer
        except (RuntimeError, TypeError) as e:
            logger.warning(f"Failed to set up progress timer for {mod_id}: {e}")
            timer.deleteLater()

    def get_repair_candidates(self) -> list[dict[str, Any]]:
        """Select installed server mods most likely causing a version mismatch."""
        parent = self.parent
        installed_by_id = {
            str(mod["mod_id"]): mod
            for mod in parent._current_mods
            if mod.get("is_installed")
            and mod.get("mod_id") is not None
            and parent._mod_timestamp(mod) > 0
        }
        installed = sorted(
            installed_by_id.values(),
            key=parent._mod_timestamp,
            reverse=True,
        )
        if not installed:
            return []

        now = int(time.time())
        try:
            threshold = parent.mod_info_manager.RECENT_UPDATE_THRESHOLD
        except AttributeError:
            logger.warning("RECENT_UPDATE_THRESHOLD not available; using fallback")
            threshold = 86400 * 30
        recent = [
            mod for mod in installed if now - parent._mod_timestamp(mod) <= threshold
        ]
        return recent

    def get_missing_mods(self) -> list[dict[str, Any]]:
        """Return server mods that are not installed locally."""
        parent = self.parent
        missing_by_id = {
            str(mod["mod_id"]): mod
            for mod in parent._current_mods
            if not mod.get("is_installed") and mod.get("mod_id") is not None
        }
        return list(missing_by_id.values())

    def handle_repair_recent_mods(self) -> None:
        """Handle repair button click."""
        parent = self.parent
        try:
            candidates = self.get_repair_candidates()
            missing = self.get_missing_mods()
        except (AttributeError, RuntimeError, KeyError, ValueError) as e:
            logger.error("Failed to compute repair candidates: %s", e, exc_info=True)
            parent._show_message_box(
                QMessageBox.Icon.Critical,
                _("Repair Mods"),
                _("Unable to determine mods to repair."),
            )
            return
        if not candidates and not missing:
            parent._show_message_box(
                QMessageBox.Icon.Information,
                _("Repair Mods"),
                _("No server mods to repair or install."),
            )
            return

        lines: list[str] = []
        if candidates:
            lines.append(_("The following recently updated mods will be repaired:"))
            lines.append("")
            for mod in candidates:
                date_text = format_time_updated(parent._mod_timestamp(mod))
                lines.append(
                    _("• {} (updated {})").format(
                        mod.get("mod_name", mod["mod_id"]), date_text
                    )
                )
            lines.append("")
            lines.append(
                _(
                    "Their local files and Steam ACF entries will be deleted, "
                    "then re-downloaded from the Workshop."
                )
            )
        if missing:
            if candidates:
                lines.append("")
            lines.append(_("The following missing mods will be installed:"))
            lines.append("")
            for mod in missing:
                lines.append(_("• {}").format(mod.get("mod_name", mod["mod_id"])))

        reply = parent._create_message_box(
            QMessageBox.Icon.Question,
            _("Repair Mods"),
            "\n".join(lines),
            (
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel
            ),
        ).exec()
        if reply != QMessageBox.StandardButton.Yes:
            return

        if not self._try_acquire_lock(OPERATION_LOCK_REPAIR):
            parent._show_message_box(
                QMessageBox.Icon.Information,
                _("Operation in Progress"),
                _("A repair operation is already running for this widget."),
            )
            return

        mod_ids = [str(mod["mod_id"]) for mod in candidates + missing]
        cancellation_token = CancellationToken()
        parent.set_current_cancellation_token(cancellation_token)
        parent.setup_repair_progress(mod_ids)
        self._supervised_task(
            parent._async_repair_mods(mod_ids, cancellation_token),
            OPERATION_LOCK_REPAIR,
            cancellation_token=cancellation_token,
        )

    def setup_repair_progress(self, mod_ids: list[str]) -> None:
        """Set up progress UI before starting the repair."""
        parent = self.parent
        parent.installed_mods_tracker.reset()

        # Setup progress cell widgets for each mod being repaired
        for mod_id in mod_ids:
            parent._progress_handlers.setup_mod_progress(mod_id)

        # Also setup the main progress bar for overall progress
        parent.progress_manager.setup_download_progress(
            progress_bar=parent.progress_bar,
            button=None,
            initial_message=ngettext(
                "Preparing to repair {} mod...",
                "Preparing to repair {} mods...",
                len(mod_ids),
            ).format(len(mod_ids)),
        )
        parent.progress_bar.setVisible(True)
        parent.progress_bar.setRange(0, 100)
        parent.progress_bar.setValue(0)
        parent.progress_bar.raise_()

    async def async_repair_mods(
        self,
        mod_ids: list[str],
        cancellation_token: CancellationToken | None = None,
    ) -> None:
        """Repair mods asynchronously: delete local files then re-download."""
        parent = self.parent
        mod_controller = parent._mod_controller
        if mod_controller is None:
            logger.error("Mod management controller not available for repair")
            parent._on_worker_error(_("Mod management controller is not available."))
            parent._progress_handlers._finish_operation_ui()
            self._release_lock(OPERATION_LOCK_REPAIR)
            return

        try:
            result: ModOperationResult = await mod_controller.repair_server_mods(
                mod_ids,
                progress_callback=self._create_mod_progress_callback(mod_ids),
                cancellation_token=cancellation_token,
            )
        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.error(f"Exception during mod repair: {e}", exc_info=True)
            parent._on_worker_error(str(e))
            parent._progress_handlers._finish_operation_ui()
            self._release_lock(OPERATION_LOCK_REPAIR)
            return

        try:
            await parent._async_on_controller_update_finished(
                result, requested_mod_ids=mod_ids
            )
        finally:
            self._release_lock(OPERATION_LOCK_REPAIR)

    def handle_delete_mod(self, mod_id: str) -> None:
        """Handle delete button click for a single mod."""
        parent = self.parent
        if parent.on_delete_mod:
            parent.on_delete_mod(mod_id)
            single_shot(1000, parent._refresh_mod_list_after_operation)
            return

        mod_name = next(
            (
                str(mod.get("mod_name"))
                for mod in (getattr(parent, "_current_mods", None) or [])
                if str(mod.get("mod_id")) == str(mod_id) and mod.get("mod_name")
            ),
            "",
        )
        mod_label = f"{mod_name} (ID: {mod_id})" if mod_name else str(mod_id)
        reply = parent._create_message_box(
            QMessageBox.Icon.Question,
            _("Delete Mod"),
            _("Are you sure you want to delete mod {}?").format(mod_label)
            + "\n"
            + _("The mod files will be permanently deleted."),
            (
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel
            ),
        ).exec()
        if reply != QMessageBox.StandardButton.Yes:
            return

        if not self._try_acquire_lock(OPERATION_LOCK_DELETE):
            parent._show_message_box(
                QMessageBox.Icon.Information,
                _("Operation in Progress"),
                _("A delete operation is already running for this widget."),
            )
            return

        self._supervised_task(parent._async_delete_mod(mod_id), OPERATION_LOCK_DELETE)

    async def async_delete_mod(self, mod_id: str) -> None:
        """Delete a single mod asynchronously."""
        parent = self.parent
        mod_controller = parent._mod_controller
        if mod_controller is None:
            parent._show_message_box(
                QMessageBox.Icon.Critical,
                _("Error"),
                _(
                    "Mod management controller not available for deleting mod {}."
                ).format(mod_id),
            )
            self._release_lock(OPERATION_LOCK_DELETE)
            return

        try:
            _remove_ok, folder_deleted = await mod_controller.delete_mod_folder(mod_id)
            if not (_remove_ok and folder_deleted):
                logger.error(
                    f"Failed to delete mod {mod_id} - remove_ok={_remove_ok}, folder_deleted={folder_deleted}"
                )
                parent._show_message_box(
                    QMessageBox.Icon.Warning,
                    _("Error"),
                    _("Failed to delete mod {}.").format(mod_id)
                    + "\n\n"
                    + _("The mod folder may not exist or may be protected."),
                )
                # The mod files may be gone even though the folder removal
                # failed. Refresh so the status cell stops claiming
                # "\u2713 Installed" for a mod that is no longer on disk.
                if parent._current_mod_ids:
                    parent.request_invalidate(reason="delete_mod_failed")
                    parent.request_refresh(
                        parent._current_mod_ids,
                        force_refresh=True,
                        reason="delete_mod_failed",
                    )
            else:
                logger.info(f"Successfully deleted mod {mod_id}")
                if parent._current_mod_ids:
                    parent.request_invalidate(reason="delete_mod")
                    parent.request_refresh(
                        parent._current_mod_ids,
                        force_refresh=True,
                        reason="delete_mod",
                    )
        except (AttributeError, RuntimeError, OSError, KeyError, ValueError) as e:
            logger.error(f"Exception while deleting mod {mod_id}: {e}", exc_info=True)
            parent._show_message_box(
                QMessageBox.Icon.Critical,
                _("Error"),
                _("Failed to delete mod {}.").format(mod_id)
                + "\n\n"
                + _("Error: {}").format(e),
            )
        finally:
            self._release_lock(OPERATION_LOCK_DELETE)

    def open_workshop_page(self, mod_id: str) -> None:
        """Open the Steam Workshop page for the specified mod.

        The controller blocks up to 10s waiting on AsyncRuntime for the
        Steam check, so the call is offloaded to a worker thread instead of
        freezing the GUI thread.
        """
        parent = self.parent
        mod_controller = parent._mod_controller
        if mod_controller is None:
            logger.error(
                "Mod management controller not available for opening Workshop page."
            )
            return

        async def _open() -> bool:
            return bool(
                await asyncio.to_thread(mod_controller.open_workshop_page, mod_id)
            )

        def _report(success: bool) -> None:
            if success:
                return
            logger.warning("Unable to open the Workshop page for mod %s", mod_id)
            # Emitting on the GUI-thread widget from the AsyncRuntime
            # thread queues delivery to the GUI thread automatically.
            parent._workshop_open_failed.emit(mod_id)

        def _on_done(future: Future[bool]) -> None:
            try:
                _report(bool(future.result()))
            except Exception:  # pylint: disable=broad-exception-caught
                _report(False)

        runtime = parent._async_runtime
        try:
            if runtime is None:
                raise RuntimeError("AsyncRuntime not available")
            future = runtime.submit_coroutine(_open)
        except RuntimeError:
            # Runtime unavailable (shutdown): run the blocking call on a
            # QThreadPool worker rather than freezing the GUI thread.
            self._open_workshop_page_sync_fallback(mod_controller, mod_id, _report)
            return
        future.add_done_callback(_on_done)

    @staticmethod
    def _open_workshop_page_sync_fallback(
        mod_controller: Any, mod_id: str, report: Callable[[bool], None]
    ) -> None:
        """Open the Workshop page via a QThreadPool worker.

        Used when AsyncRuntime is unavailable; the worker result is
        marshalled back through ``WorkerSignals`` (queued delivery).
        """
        worker = Worker(
            lambda: bool(mod_controller.open_workshop_page(mod_id)),
            name="Workshop Page",
        )
        worker.signals.result.connect(report)
        worker.signals.error.connect(lambda _err: report(False))
        pool: QThreadPool | None = QThreadPool.globalInstance()
        if pool is not None:
            pool.start(worker)
        else:
            report(False)

    def install_all_missing(self) -> None:
        """Install all mods that are not installed locally."""
        parent = self.parent
        missing = parent.get_mods_needing_install()
        self._batch_mod_operation(
            missing,
            _("Installing"),
            _("An install operation"),
            "install all",
        )

    def update_all_outdated(self) -> None:
        """Update all mods that need updating."""
        parent = self.parent
        outdated = parent.get_mods_needing_update()
        self._batch_mod_operation(
            outdated,
            _("Updating"),
            _("An update operation"),
            "update all",
        )

    def install_and_update_all(self) -> None:
        """Install and update all mods that need it in a single operation."""
        parent = self.parent
        missing = parent.get_mods_needing_install()
        outdated = parent.get_mods_needing_update()
        combined = missing + [m for m in outdated if m not in missing]
        if not combined:
            parent.mods_status_changed.emit()
            return
        ui_action = (
            _("Installing & Updating")
            if missing and outdated
            else (_("Installing") if missing else _("Updating"))
        )
        self._batch_mod_operation(
            combined,
            ui_action,
            _("An install/update operation"),
            "install & update all",
        )

    def _batch_mod_operation(
        self,
        mod_ids: list[str],
        ui_action: str,
        lock_message: str,
        operation_name: str,
    ) -> None:
        """Shared logic for install_all_missing and update_all_outdated."""
        parent = self.parent
        if not mod_ids:
            parent.mods_status_changed.emit()
            return

        if not self._try_acquire_lock(OPERATION_LOCK_INSTALL):
            parent._show_message_box(
                QMessageBox.Icon.Information,
                _("Operation in Progress"),
                _("{} is already running for this widget.").format(lock_message),
            )
            parent.mods_status_changed.emit()
            return

        cancellation_token = CancellationToken()
        parent.set_current_cancellation_token(cancellation_token)
        self._prepare_batch_ui(mod_ids, ui_action)
        self._supervised_task(
            self._async_batch_operation(mod_ids, operation_name, cancellation_token),
            OPERATION_LOCK_INSTALL,
            cancellation_token=cancellation_token,
        )

    def _prepare_batch_ui(
        self,
        mod_ids: list[str],
        action: str,
    ) -> None:
        """Set up progress UI for a batch install/update operation."""
        parent = self.parent
        parent.installed_mods_tracker.reset()
        for mod_id in mod_ids:
            parent._progress_handlers.setup_mod_progress(mod_id)

        parent.progress_manager.setup_download_progress(
            progress_bar=parent.progress_bar,
            button=None,
            initial_message=ngettext(
                "{} {} mod...", "{} {} mods...", len(mod_ids)
            ).format(action, len(mod_ids)),
        )
        parent.progress_bar.setVisible(True)
        parent.progress_bar.setRange(0, 100)
        parent.progress_bar.setValue(0)
        parent.progress_bar.raise_()

    async def _async_batch_operation(
        self,
        mod_ids: list[str],
        operation_name: str,
        cancellation_token: CancellationToken | None = None,
    ) -> None:
        """Execute a batch mod install or update operation."""
        parent = self.parent
        mod_controller = parent._mod_controller
        if mod_controller is None:
            logger.error(
                "Mod management controller not available for %s", operation_name
            )
            parent._on_worker_error(_("Mod management controller is not available."))
            parent._progress_handlers._finish_operation_ui()
            self._release_lock(OPERATION_LOCK_INSTALL)
            return

        try:
            result: ModOperationResult = await mod_controller.update_server_mods(
                mod_ids,
                progress_callback=self._create_mod_progress_callback(mod_ids),
                cancellation_token=cancellation_token,
            )
        except (
            AttributeError,
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            ConnectionError,
            TimeoutError,
        ) as e:
            logger.error(f"[DIAGNOSTIC] Exception in update_server_mods: {e}")
            parent._on_worker_error(str(e))
            parent._progress_handlers._finish_operation_ui()
            self._release_lock(OPERATION_LOCK_INSTALL)
            return

        try:
            await parent._async_on_controller_update_finished(
                result, requested_mod_ids=mod_ids
            )
        finally:
            self._release_lock(OPERATION_LOCK_INSTALL)
